"""Two emulator cores joined by a virtual link cable (#363): the building block for a trade partner.

`game/_mgba_link_build.py` compiles the host half of libmgba's SIO lockstep (an optional second extension: `python -m game._mgba_link_build`). A `TwoCoreLink` loads the ROM twice, attaches both
cores to the lockstep and steps them together — on one thread, always the core that is behind, so a link runs the same way every time however busy the machine is. Each core is a normal
`NativeMGBAClient` (with a `LeafGreenReader`), and its `run_frames` is replaced by the pair's, so anything that drives one client advances both.

`cable_club_trade` drives the game's own Cable Club from two states standing at the Pokémon Center 2F counter: link-up, the walk to the seats, the trade screens, the evolution scene. The
game does every step (the link protocol, the trade, the evolution); this only presses buttons, with the timing made deterministic by `press` (each core holds its keys for its OWN frames).
"""
from __future__ import annotations

import os
import tempfile
import time
from collections import deque
from pathlib import Path

# GBA key bits (the same masks as game/mgba_core.py; not imported from it so this module loads where the compiled binding is absent, e.g. CI's unit-test jobs).
A, B, RIGHT, LEFT, UP, DOWN = 1 << 0, 1 << 1, 1 << 4, 1 << 5, 1 << 6, 1 << 7
TRADE_CENTER = (0, 1)
CB2_OVERWORLD = 0x080565B5                       # gMain.callback2 on the free field
CB2_TRADE_SCREEN = 0x0804D639                    # gMain.callback2 while the "Choose a POKéMON." trade screen is up (this LeafGreen build)
# The trade screen's own state (decomp src/trade.c, struct `sTradeMenu`; addresses found on this build by differential snapshots, #487): the static pointer is non-null only while the screen
# is up (it is NOT cleared afterwards, so check callback2 too), the cursor position is the index of `_CURSOR_MOVES` (0-5 own party, 6-11 partner's, 12 Cancel), the callback id says which
# sub-state the screen is in.
TRADE_MENU_PTR = 0x02031DA8
TRADE_CURSOR_OFFSET, TRADE_CALLBACK_OFFSET = 0x35, 0x6F
CB_MAIN_MENU, CB_SELECTED_MON, CB_SHOW_MON_SUMMARY, CB_CONFIRM_TRADE_PROMPT, CB_CANCEL_TRADE_PROMPT, CB_HANDLE_TRADE_CANCELED = 0, 1, 2, 3, 4, 8
CB_IDLE = 100                                    # the answer to "Is this trade okay?" is given (YES, or NO / cancel): the core waits for its partner
CB2_SUMMARY_SCREEN = 0x08137EC1                  # gMain.callback2 on a Pokémon's SUMMARY screen (opened from the trade screen's SUMMARY / TRADE menu, or by selecting the partner's Pokémon)
CB2_LINK_ERROR = 0x0800AF2D                      # gMain.callback2 on "Communication error… turn the power OFF and ON": over a cable no button leaves it (only a reset)
LINK_ERROR_STATUS = 0x02022854                   # sLinkErrorBuffer.status (src/link.c): why the game gave up. 0x1000 hardware, 0x2000 checksum, 0x4000 queue full, 0x10000 / 0x40000 master / slave lag; 0 = it timed out
# How far ahead of the master the partner runs within a frame, in scanlines. It decides when the slave "goes live" at each (re)connection, and that must not happen while its LinkMain1 runs
# (scanlines ~165-220, right after V-blank): see _mgba_link_build. This lead puts it near scanline 75, the middle of the safe stretch.
PARTNER_LEAD = 141


class LinkError(RuntimeError):
    pass


FAILURE_DIR = Path(os.environ.get("LINK_FAILURE_DIR") or Path(__file__).resolve().parent.parent / "logs" / "link_failures")


def _failure(pair: "TwoCoreLink", why: str) -> LinkError:
    """The LinkError to raise, after writing what both cores were showing to FAILURE_DIR/<time>/ (a state and a screenshot per core, the last key steps, the callbacks). The Cable Club
    choreography failed intermittently inside the full live suite and never alone (#487): the next failure must leave evidence. Never raises."""
    try:
        d = Path(FAILURE_DIR) / time.strftime("%Y%m%d-%H%M%S")
        d.mkdir(parents=True, exist_ok=True)
        notes = [why, f"callbacks {[hex(c.read32(0x030030F4)) for c in pair.clients]}", f"maps {pair.maps()}", f"frames {pair.frame_counters()}", f"sio modes {pair.sio_modes()}",
                 f"link error status {[hex(c.read32(LINK_ERROR_STATUS)) for c in pair.clients]}",
                 "last key steps (keys0, keys1, hold, rest):"] + [f"  {h}" for h in pair.history]
        for i, c in enumerate(pair.clients):
            c.save_state_file(str(d / f"core{i}.ss1"))
            (d / f"core{i}.png").write_bytes(c.framebuffer_png())
        (d / "notes.txt").write_text("\n".join(notes) + "\n")
        why = f"{why} [evidence: {d}]"
    except Exception:
        pass
    return LinkError(why)


def available() -> bool:
    """True when both compiled extensions import (the main binding and the link module) and the link module is not an old build (one without link_unplug)."""
    try:
        import game._mgba_native  # noqa: F401
        from game._mgba_link import lib
    except Exception:
        return False
    return hasattr(lib, "link_unplug")


class UndoPoint:
    """The game as it was before a link-up, to go back to when the link fails: a link error screen cannot be left, and a link cut off half-way leaves the game waiting for a partner that is gone.

    The cartridge save goes back too, unlike with load_state: the Cable Club saves the game before the link and after every trade, and a save newer than the restored game would win at "Continue"."""

    def __init__(self, client):
        self._client = client
        fd, self._path = tempfile.mkstemp(prefix="link_undo_", suffix=".ss1")
        os.close(fd)
        try:
            ok = client.save_state_file(self._path)
        except BaseException:
            self.discard()
            raise
        if not ok:
            self.discard()
            raise LinkError("could not save the game's state before the link-up")

    def restore(self) -> bool:
        """Call after the pair is closed."""
        from game._mgba_link import lib
        return bool(lib.link_restore_state(self._client._h, self._path.encode()))

    def discard(self) -> None:
        if os.path.exists(self._path):
            os.unlink(self._path)


class TwoCoreLink:
    """Two cores running the same ROM, linked. Core 0 is the cable's master (the player who opens the link), core 1 the slave."""

    def __init__(self, rom_path: str | None = None, clients: list | None = None):
        """Either `rom_path` (both cores are created here) or `clients` — two ready NativeMGBAClients (core 0 the master). A client passed in is NOT closed with the pair, and its own
        `run_frames` comes back on close (see with_partner)."""
        from game._mgba_link import lib as link
        from game.memory_reader import LeafGreenReader
        from game.mgba_core import NativeMGBAClient
        self._link = link
        if link.link_create() != 0:
            raise LinkError("a link already exists in this process (one at a time): close() it first")
        self.clients: list = []
        self._owned: list[bool] = []
        try:
            if clients is None:
                for _ in range(2):                       # one at a time: a second core that fails to load must still close the first (close() below)
                    self.clients.append(NativeMGBAClient(os.path.expanduser(rom_path), show_window=False))
                    self._owned.append(True)
            else:
                self._owned = [False] * len(clients)
                self.clients = list(clients)
            self.ids = [link.link_attach(c._h) for c in self.clients]
            link.link_align(PARTNER_LEAD)
        except Exception:
            self.close()
            raise
        if self.ids != [0, 1]:
            self.close()
            raise LinkError(f"could not attach both cores to the lockstep (ids {self.ids})")
        self.readers = [LeafGreenReader(c) for c in self.clients]
        self.history: deque = deque(maxlen=40)            # the last key steps (keys0, keys1, hold, rest): what a failure was the end of (#487)
        for c in self.clients:
            c.run_frames = self.run                         # a tap / hold / tick on either client steps the whole pair

    @classmethod
    def with_partner(cls, main_client, partner_rom: str, partner_state: str) -> "TwoCoreLink":
        """Link a RUNNING client (the main runtime's) to a fresh partner core restored from `partner_state`. The partner is created and closed here; the main client is left as it was."""
        from game.mgba_core import NativeMGBAClient
        partner = NativeMGBAClient(os.path.expanduser(partner_rom), show_window=False)
        try:
            if not partner.load_state_file(str(partner_state)):
                raise LinkError(f"could not load the partner state {partner_state}")
            pair = cls(clients=[main_client, partner])
        except Exception:
            partner.close()
            raise
        pair._owned = [False, True]
        try:
            pair.run(30)
        except Exception:
            pair.close()           # a stalled settle run must not leave the lockstep registered ("a link already exists"), the partner core open, or the main client's run_frames bound to the dead pair (#468)
            raise
        return pair

    def load_states(self, path0: str, path1: str | None = None) -> None:
        """Restore a saved state on each core (the second defaults to the first's: two copies of one player)."""
        self._link.link_unplug()                            # a state load clears the core's timers, the cable's among them
        try:
            for c, path in zip(self.clients, (path0, path1 or path0)):
                if not c.load_state_file(str(path)):
                    raise LinkError(f"could not load the state {path}")
        finally:
            self._link.link_align(PARTNER_LEAD)             # plugs it back; the states brought their own place in the frame
        self.run(30)

    def run(self, frames: int, timeout_ms: int = 20000) -> None:
        """Advance both cores by at least `frames`; neither leads the other by more than a few frames. A LinkError means the lockstep deadlocked, or the game itself gave the link up."""
        self.press(0, 0, hold=0, rest=frames, timeout_ms=timeout_ms)

    def press(self, keys0: int = 0, keys1: int = 0, hold: int = 6, rest: int = 24, timeout_ms: int = 20000) -> None:
        """One input step: core 0 holds `keys0` and core 1 `keys1` for their own first `hold` frames, then both run on to `hold + rest` frames in all."""
        self.history.append((keys0, keys1, hold, rest))
        frames = int(hold + rest)
        main = self.clients[0]                                 # the pair's run replaces the client's own frame stepper, so what that stepper does is done here: the frame count the run log
        main.frame_count = getattr(main, "frame_count", 0) + frames       # prices a tool call by, and the skill's frame budget (a link stuck re-pressing the same keys is what it cuts)
        wd = getattr(main, "watchdog", None)
        if wd is not None:
            wd.advance(frames)
        if self._link.link_run_keys(frames, int(timeout_ms), int(keys0), int(keys1), int(hold)):
            raise _failure(self, f"the link stalled after {self.frame_counters()} frames (deadlock; SIO modes {self.sio_modes()})")
        if any(c.read32(0x030030F4) == CB2_LINK_ERROR for c in self.clients):      # stop at the step it happened: pressing on only buries the evidence, and nothing leaves that screen
            raise _failure(self, "the game reports a communication error")

    def frame_counters(self) -> list[int]:
        return [self._link.link_frame_counter(i) for i in (0, 1)]

    def sio_modes(self) -> list[int]:
        """The serial mode each game has selected (libmgba GBASIOMode: 0 = Normal-8, 1 = Normal-32, 2 = Multi-player — the Cable Club link)."""
        return [self._link.link_mode(i) for i in (0, 1)]

    def maps(self) -> list[tuple]:
        return [tuple(r.read_current_map()) for r in self.readers]

    def positions(self) -> list[tuple | None]:
        """Each core's player tile (x, y), or None while it cannot be read (a map still loading)."""
        out = []
        for r in self.readers:
            try:
                out.append(tuple(r.read_player_pos()))
            except Exception:
                out.append(None)
        return out

    def parties(self) -> list[list[tuple]]:
        """[(species, level), …] for each core's party."""
        return [[(m.species_name, m.level) for m in r.read_party()] for r in self.readers]

    def close(self) -> None:
        self._link.link_destroy()
        for c, owned in zip(self.clients, self._owned):
            c.__dict__.pop("run_frames", None)              # back to the client's own stepping
            if owned:
                c.close()                                   # the client owns its core (its __del__ would free it a second time)
        self.clients = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


# The trade screen's cursor (decomp src/trade.c sCursorMoveDestinations): positions 0-5 are the player's party (two columns, row-major), 6-11 the partner's, 12 is Cancel. Per position, the
# destination lists for UP, DOWN, LEFT, RIGHT: the first one that holds a Pokémon (or Cancel) is taken, and none means position 0.
_CURSOR_MOVES = (
    ((4, 2, 12, 12, 0, 0), (2, 4, 12, 12, 0, 0), (7, 6, 1, 0, 0, 0), (1, 6, 7, 0, 0, 0)),
    ((5, 3, 12, 12, 0, 0), (3, 5, 12, 12, 0, 0), (0, 7, 6, 1, 0, 0), (6, 7, 0, 1, 0, 0)),
    ((0, 0, 0, 0, 0, 0), (4, 0, 0, 0, 0, 0), (9, 8, 7, 6, 0, 0), (3, 1, 0, 0, 0, 0)),
    ((1, 1, 1, 1, 0, 0), (5, 1, 1, 1, 0, 0), (2, 9, 8, 7, 0, 0), (8, 9, 6, 6, 0, 0)),
    ((2, 2, 2, 2, 0, 0), (0, 0, 0, 0, 0, 0), (11, 10, 9, 8, 7, 6), (5, 3, 1, 0, 0, 0)),
    ((3, 3, 3, 3, 0, 0), (1, 1, 1, 1, 0, 0), (4, 4, 4, 4, 0, 0), (10, 8, 6, 0, 0, 0)),
    ((10, 8, 12, 0, 0, 0), (8, 10, 12, 0, 0, 0), (1, 0, 0, 0, 0, 0), (7, 0, 1, 0, 0, 0)),
    ((12, 0, 0, 0, 0, 0), (9, 12, 0, 0, 0, 0), (6, 0, 0, 0, 0, 0), (0, 0, 0, 0, 0, 0)),
    ((6, 0, 0, 0, 0, 0), (10, 6, 0, 0, 0, 0), (3, 2, 1, 0, 0, 0), (9, 7, 0, 0, 0, 0)),
    ((7, 0, 0, 0, 0, 0), (11, 12, 0, 0, 0, 0), (8, 0, 0, 0, 0, 0), (2, 1, 0, 0, 0, 0)),
    ((8, 0, 0, 0, 0, 0), (6, 0, 0, 0, 0, 0), (5, 4, 3, 2, 1, 0), (11, 9, 7, 0, 0, 0)),
    ((9, 0, 0, 0, 0, 0), (12, 0, 0, 0, 0, 0), (10, 0, 0, 0, 0, 0), (4, 2, 0, 0, 0, 0)),
    ((11, 9, 7, 6, 0, 0), (7, 6, 0, 0, 0, 0), (12, 0, 0, 0, 0, 0), (12, 0, 0, 0, 0, 0)),
)
_CANCEL = 12


def _cursor_path(start: int, goal: int, own: int, other: int) -> list[int]:
    """The shortest key sequence on the trade screen from cursor position `start` to `goal`, with `own` Pokémon on the player's side and `other` on the partner's (breadth-first search over the
    game's own cursor table). A position holds something when it is Cancel or within the party counts."""
    active = {i for i in range(6) if i < own} | {6 + i for i in range(6) if i < other} | {_CANCEL}
    keys = (UP, DOWN, LEFT, RIGHT)
    seen, queue = {start: []}, [start]
    for pos in queue:
        if pos == goal:
            return seen[pos]
        for k, dests in zip(keys, _CURSOR_MOVES[pos]):
            new = next((d for d in dests if d in active), 0)
            if new not in seen:
                seen[new] = seen[pos] + [k]
                queue.append(new)
    raise LinkError(f"no way to move the trade cursor from {start} to {goal} ({own}/{other} Pokémon)")


def _poll_callbacks(pair: TwoCoreLink) -> list[int]:
    return [c.read32(0x030030F4) for c in pair.clients]


SEATS = ((4, 5), (7, 5))                         # the Trade Center's two seats: master, slave. Stepping onto a seat starts the trade link
APPROACH_ROW = 6                                 # the row below them: the way in is up the entrance column, along this row, then up onto the seat


def _seat_key(pos, seat) -> int:
    """The one key that takes a core one tile toward its seat from where it REALLY is (0 = on it, or its position is unreadable). Not a fixed script: the tile each core starts on after the walk
    into the room is not always the same, and the old script left the slave one tile past its seat ((8,5), not (7,5)) — the link never started and the trade screen never came up."""
    if pos is None or tuple(pos) == tuple(seat):
        return 0
    x, y = pos
    sx, sy = seat
    if y > APPROACH_ROW:
        return UP                                # out of the entrance column first
    if y < sy:
        return DOWN                              # overshot past the seat row
    if y == sy:                                  # on the seat row but not on the seat: slide along it
        return RIGHT if x < sx else LEFT
    if x != sx:                                  # on the approach row: along it to the seat's column
        return RIGHT if x < sx else LEFT
    return UP                                    # under the seat: step onto it


def enter_trade_room(pair: TwoCoreLink, max_presses: int = 300) -> None:
    """Both players stand at the Pokémon Center 2F counter (the `cable_club_counter` fixture): talk to the attendant, mash A through "Trade Center", the save prompt and the link-up until both are
    in the Trade Center room, walk to the two seats — (4,5) for the master, (7,5) for the slave; stepping onto a seat starts the trade link — and wait for the trade screen. Ends on it."""
    for _ in range(max_presses):
        if pair.maps() == [TRADE_CENTER, TRADE_CENTER]:
            break
        pair.press(A, A, hold=6, rest=24)
    else:
        raise _failure(pair, f"never reached the Trade Center (maps {pair.maps()})")
    pair.run(60)
    for _ in range(80):                                                          # walk each core to ITS seat, one step per press, from where it really is; then "Communication standby…"
        if all(cb == CB2_TRADE_SCREEN for cb in _poll_callbacks(pair)):
            break
        keys = [_seat_key(p, s) for p, s in zip(pair.positions(), SEATS)]
        if any(keys):
            pair.press(*keys, hold=16, rest=4)
        else:
            pair.run(30)                                                         # both on their seats: the link and the trade screen take a moment
    else:
        raise _failure(pair, f"the trade screen never came up (positions {pair.positions()}, seats {SEATS})")
    pair.run(600)                                                                # let the screen finish fading in and both sides settle before any input


def on_summary_screen(core) -> bool:
    """True while `core` shows a Pokémon's SUMMARY screen."""
    return core.read32(0x030030F4) == CB2_SUMMARY_SCREEN


def _normalize_key(state: tuple[int, int] | None, summary: bool) -> int:
    """The one key that takes a core back to the trade screen's main menu, from what it shows NOW (0 = it is there, or in a transition: wait)."""
    if summary:
        return B
    if state is None:
        return 0
    callback, _ = state
    if callback in (CB_SELECTED_MON, CB_SHOW_MON_SUMMARY, CB_CONFIRM_TRADE_PROMPT, CB_CANCEL_TRADE_PROMPT):
        return B
    if callback == CB_HANDLE_TRADE_CANCELED:
        return A
    return 0


def _settle_main_menu(pair: TwoCoreLink, max_steps: int = 60) -> None:
    """Both cores on the trade screen's main menu ("Choose a POKéMON."), seen twice in a row, with no menu, summary or prompt left open by an earlier press (#487): every swap starts from a known
    place, not from wherever the last one left a stray key."""
    calm = 0
    for _ in range(max_steps):
        states = [trade_menu_state(c) for c in pair.clients]
        keys = [_normalize_key(st, on_summary_screen(c)) for st, c in zip(states, pair.clients)]
        if any(keys):
            calm = 0
            pair.press(*keys, hold=6, rest=40)
        elif all(st is not None and st[0] == CB_MAIN_MENU for st in states):
            calm += 1
            if calm >= 2:
                return
            pair.run(20)
        else:
            calm = 0
            pair.run(40)
    raise _failure(pair, f"the trade screen never settled on its main menu (menus {[trade_menu_state(c) for c in pair.clients]})")


def _pick_key(state: tuple[int, int] | None, summary: bool, target: int, own: int, other: int, downs: int) -> tuple[int, int]:
    """(key, DOWN presses so far in this SUMMARY / TRADE menu) for one core that wants to trade its party slot `target`, from what its screen shows NOW — never from a script: a key sent from the wrong
    place opens a SUMMARY on one core while the other commits to a trade nobody answers (#487). 0 = wait (the partner, a fade, the link exchange)."""
    if summary:
        return B, 0                                                           # a SUMMARY opened by mistake: back to the trade screen
    if state is None:
        return 0, downs
    callback, cursor = state
    if callback == CB_MAIN_MENU:
        if cursor == target:
            return A, 0                                                       # opens the SUMMARY / TRADE menu for the Pokémon under the cursor
        try:
            return _cursor_path(cursor, target, own, other)[0], 0
        except LinkError:
            return B, 0
    if callback == CB_SELECTED_MON:
        # SUMMARY is the first entry and TRADE the second, and the menu does not wrap round: two DOWNs reach TRADE even if one is lost, then A.
        return (DOWN, downs + 1) if downs < 2 else (A, downs)
    if callback == CB_CONFIRM_TRADE_PROMPT:
        return A, downs                                                       # "Is this trade okay?": YES is the first entry
    return 0, downs                                                           # waiting: our own choice sent, the partner's, the prompt not drawn yet, the answer given (CB_IDLE)


def _identities(pair: TwoCoreLink) -> list[list[int]]:
    """Each core's party as the Pokémon's personality values: they survive an evolution and a level-up, so they tell WHICH Pokémon is in a slot."""
    return [[m.personality for m in r.read_party()] for r in pair.readers]


def swap(pair: TwoCoreLink, give0: int, give1: int, attempts: int = 3) -> None:
    """On the trade screen: trade party slot `give0` (0-based) of core 0 for `give1` of core 1 and sit through the animation and any evolution scene. The game then offers another trade, so the
    pair is left on the trade screen again. (Each side's received Pokémon takes the slot its own gave from.)

    Driven by what each core's screen shows, and CHECKED: after the trade the two Pokémon must really have changed places. A swap that came back to the trade screen without trading (a stray key had
    opened a SUMMARY, #487) is tried again from the main menu, and if it still does not happen it fails with evidence instead of reporting a trade that never was."""
    for attempt in range(attempts):
        _settle_main_menu(pair)
        before = _identities(pair)
        counts = [len(p) for p in before]
        _commit_to_trade(pair, (give0, give1), counts)
        _sit_through_trade(pair)
        after = _identities(pair)
        if after[0][give0] == before[1][give1] and after[1][give1] == before[0][give0]:
            return
    raise _failure(pair, f"the trade of slots {give0}/{give1} never happened after {attempts} tries (party identities before {before}, after {after})")


def _commit_to_trade(pair: TwoCoreLink, gives: tuple[int, int], counts: list[int], max_steps: int = 160) -> None:
    """Steer each core to its slot, into the TRADE entry and through "Is this trade okay?" YES, one key at a time from its own screen; returns when both have answered (or the screen already left
    the menu for the trade animation)."""
    downs = [0, 0]
    answered = [False, False]
    for _ in range(max_steps):
        states = [trade_menu_state(c) for c in pair.clients]
        for i, st in enumerate(states):
            if st is not None and st[0] == CB_IDLE:
                answered[i] = True
            elif st is None and not on_summary_screen(pair.clients[i]) and pair.clients[i].read32(0x030030F4) != CB2_TRADE_SCREEN:
                answered[i] = True                                            # already past the menus: the trade animation / evolution scene
        if all(answered):
            return
        picks = [(0, downs[i]) if answered[i] else _pick_key(states[i], on_summary_screen(pair.clients[i]), gives[i], counts[i], counts[1 - i], downs[i]) for i in (0, 1)]
        downs = [p[1] for p in picks]
        keys = [p[0] for p in picks]
        if any(keys):
            pair.press(*keys, hold=6, rest=40)
        else:
            pair.run(40)                                                      # both waiting: time, not keys
    raise _failure(pair, f"never reached the end of the trade menus (menus {[trade_menu_state(c) for c in pair.clients]}, picks {gives})")


def _sit_through_trade(pair: TwoCoreLink, max_steps: int = 120) -> None:
    """The trade animation and the evolution scene: A advances their text. Only a core that is NOT on the trade screen gets an A — one that is already back on it (the other takes a step longer) would
    have its A open a Pokémon's menu and start the next swap from a wrong place (#487) — until both are back on its main menu."""
    left = False
    for _ in range(max_steps):
        on_screen = [c.read32(0x030030F4) == CB2_TRADE_SCREEN for c in pair.clients]
        left = left or not all(on_screen)
        states = [trade_menu_state(c) for c in pair.clients]
        if left and all(st is not None and st[0] == CB_MAIN_MENU for st in states):
            return
        keys = [0 if on_screen[i] else A for i in (0, 1)]
        if any(keys):
            pair.press(*keys, hold=6, rest=114)
        else:
            pair.run(60)
    raise _failure(pair, f"the trade never finished (callbacks {[hex(cb) for cb in _poll_callbacks(pair)]}, menus {[trade_menu_state(c) for c in pair.clients]})")


def trade_menu_state(core) -> tuple[int, int] | None:
    """(callback id, cursor position) of the trade screen on `core`, or None while it is not the screen being shown (or its state is unreadable)."""
    if core.read32(0x030030F4) != CB2_TRADE_SCREEN:
        return None
    ptr = core.read32(TRADE_MENU_PTR)
    if not 0x02000000 <= ptr < 0x02040000 - 0x100:
        return None
    return core.read8(ptr + TRADE_CALLBACK_OFFSET), core.read8(ptr + TRADE_CURSOR_OFFSET)


def _leave_key(state: tuple[int, int] | None, own: int, other: int) -> int:
    """The one key that moves a core toward "Cancel trade? YES", from what its trade screen shows NOW (0 = wait). Not from a fixed script: the cursor is NOT always on slot 0 when this starts (a
    stray A during the trade animation, a menu left open), and a key sent from the wrong place opens a Pokémon's SUMMARY on one core while the other waits for it for ever (#487)."""
    if state is None:
        return 0                                                              # not on the trade screen (fading out / already on the field): leave it alone
    callback, cursor = state
    if callback == CB_MAIN_MENU:
        if cursor == _CANCEL:
            return A                                                          # Cancel is selected: opens "Cancel trade?"
        try:
            path = _cursor_path(cursor, _CANCEL, own, other)
        except LinkError:
            return B
        return path[0] if path else A
    if callback == CB_CANCEL_TRADE_PROMPT:
        return A                                                              # YES is the prompt's first entry
    if callback in (CB_SELECTED_MON, CB_SHOW_MON_SUMMARY, CB_CONFIRM_TRADE_PROMPT):
        return B                                                              # back out of the SUMMARY / TRADE menu, the summary screen or a trade prompt, to the main menu
    if callback == CB_HANDLE_TRADE_CANCELED:
        return A                                                              # "the trade was canceled": A returns to the main menu (only ONE side had cancelled)
    return 0                                                                  # waiting for the partner / a transition


def leave_trade_room(pair: TwoCoreLink) -> None:
    """From the trade screen: steer each core, one key at a time, to Cancel (reading its cursor and sub-menu from RAM) and through "Cancel trade?" YES, then walk to the exit tiles — (5,8) and
    (6,8) — and Down once more ("The link will be terminated if you leave"), A through it: both are back on the Pokémon Center 2F floor and the link is closed by the game."""
    pair.run(600)                                                                # the screen has only just come back from the trade: let it finish drawing before any input
    counts = [len(p) for p in pair.parties()]
    for step in range(120):
        cbs = _poll_callbacks(pair)
        if all(cb == CB2_OVERWORLD for cb in cbs):
            break
        keys = [_leave_key(trade_menu_state(c), counts[i], counts[1 - i]) for i, c in enumerate(pair.clients)]
        if any(keys):
            pair.press(*keys, hold=6, rest=40)
        else:
            pair.run(40)                                                         # both waiting (the link exchange, a fade): time, not keys
    else:
        raise _failure(pair, f"the trade screen did not close (callbacks {[hex(cb) for cb in _poll_callbacks(pair)]}, menu {[trade_menu_state(c) for c in pair.clients]})")
    pair.run(120)
    for _ in range(2):
        pair.press(DOWN, DOWN, hold=16, rest=4)
    pair.press(RIGHT, LEFT, hold=16, rest=4)
    pair.press(DOWN, DOWN, hold=16, rest=4)
    pair.press(DOWN, DOWN, hold=16, rest=30)                                     # onto the warp: "The link will be terminated if you leave"
    for _ in range(8):
        pair.press(A, A, hold=6, rest=150)
        if all(m != TRADE_CENTER for m in pair.maps()):                          # back upstairs in whichever Pokémon Center this is
            pair.run(300)
            return
    raise _failure(pair, f"never left the Trade Center (maps {pair.maps()})")


def cable_club_trade(pair: TwoCoreLink, give0: int = 1, give1: int = 1) -> None:
    """One trade, start to finish: enter the room, swap `give0` for `give1`, leave."""
    enter_trade_room(pair)
    swap(pair, give0, give1)
    leave_trade_room(pair)


def trade_evolve(pair: TwoCoreLink, give0: int, give1: int) -> None:
    """A trade evolution with a partner: the Pokémon only evolves on the RECEIVING side, so core 0's slot `give0` goes to the partner (in exchange for its slot `give1`, a throwaway), evolves
    there, and is traded back for the throwaway — both on the same two slots, in one visit to the room."""
    enter_trade_room(pair)
    swap(pair, give0, give1)
    swap(pair, give0, give1)
    leave_trade_room(pair)
