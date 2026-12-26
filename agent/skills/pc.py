"""Pokémon storage (PC boxes): open the PC in a Pokémon Center, deposit / withdraw through the storage screen,
log off. Boxes are READ from memory (gPokemonStoragePtr); every change is DRIVEN through the real menus and
verified against memory afterwards.

Live-found addresses (this ROM): gPokemonStoragePtr = 0x03005010 (→ PokemonStorage: currentBox u8, then 14
boxes × 30 BoxPokemon × 80 bytes), storage-screen cursor area 0x02039820 (0 box grid, 1 party panel, 2 box title,
3 top buttons) and cursor position 0x02039821 (grid 0-29 = col + 6·row; buttons 0 = PARTY POKéMON, 1 = CLOSE BOX;
party panel = slot).
"""
import re

from game.constants import Addr
from game.state import GameContext, can_battle
from knowledge.places import place_name

STORAGE_CB2 = Addr.STORAGE_CB2           # gMain.callback2 while the storage screen is up
AREA_ADDR, POS_ADDR = Addr.STORAGE_CURSOR_AREA, Addr.STORAGE_CURSOR_POS
AREA_GRID, AREA_PARTY, AREA_TITLE, AREA_BUTTONS = 0, 1, 2, 3
PC_TILE_BEHAVIOR = Addr.MB_PC
BOX_SLOTS, BOX_COUNT = 30, 14


def pick_deposit_box(counts: dict, current: int) -> int | None:
    """The box a deposit should go to: the displayed one if it has room, else the next box (wrapping) with room,
    or None when all 14 boxes are full. `counts` is {box: occupied slots}."""
    for step in range(BOX_COUNT):
        b = (current + step) % BOX_COUNT
        if counts.get(b, 0) < BOX_SLOTS:
            return b
    return None


def resolve_boxed(who: str, boxes: list) -> tuple[dict | None, str]:
    """Match `who` against the boxed Pokémon: 'box:slot' (1-based box, e.g. '1:0'), else a nickname / species
    (exact first, then partial). Returns (mon, '') or (None, why) — several matches are listed, never guessed
    (the old pick-the-highest-level could grab the wrong Pokémon, or the one just deposited)."""
    key = str(who).strip().lower()
    loose = re.fullmatch(r"box\s*:?\s*(\d+)(?:\s*(?:[:/,]\s*(?:slot\s*)?|slot\s*)(\d+))?", key)             # 'box:4' / 'box 1:4' / 'box1 slot 4': the placeholder copied literally
    if loose:
        if loose.group(2) is None:
            return None, (f"{who!r} isn't a reference — write the BOX NUMBER, a colon and the SLOT, like '1:4' (box 1, slot 4: the numbers pc('list', detail=true) prints), "
                          "or just the Pokémon's name.")
        key = f"{loose.group(1)}:{loose.group(2)}"
    ref = re.fullmatch(r"(\d+)\s*:\s*(\d+)", key)
    if ref is None and re.fullmatch(r"[\d\s:]*:[\d\s:]*", key):       # digits and colons that are not BOX:SLOT ('1:', ':4', '1:2:3'): a reference gone wrong, not a name
        return None, f"{who!r} isn't a reference — a reference is BOX:SLOT, like '1:4' (1-based box, 0-based slot; see pc('list', detail=true))."
    if ref is not None:
        b, sl = int(ref.group(1)), int(ref.group(2))
        mon = next((m for m in boxes if m["box"] == b - 1 and m["slot"] == sl), None)
        return (mon, "") if mon else (None, f"Nothing at {who!r} — a reference is BOX:SLOT, like '1:4' (1-based box, 0-based slot; see pc('list', detail=true)).")
    exact = [m for m in boxes if key in (m["nickname"].lower(), m["species_name"].lower())]
    cands = exact or [m for m in boxes if key and (key in m["nickname"].lower() or key in m["species_name"].lower())]
    if not cands:
        return None, f"No Pokémon matching {who!r} in the PC."
    if len(cands) > 1:
        lst = ", ".join(f"{m['box'] + 1}:{m['slot']} {m['nickname'] or m['species_name']} ({m['species_name']} L{m['level']})"
                        for m in sorted(cands, key=lambda m: (-m["level"], m["box"], m["slot"]))[:8])
        return None, f"{len(cands)} Pokémon match {who!r}: {lst}. Call again with the 'box:slot' of the one you want."
    return cands[0], ""


def pick_grave_box(counts: dict) -> int | None:
    """The box for a Nuzlocke's dead: the LAST one with room, so the graveyard stays apart from the living (which fill from the front)."""
    return next((b for b in range(BOX_COUNT - 1, -1, -1) if counts.get(b, 0) < BOX_SLOTS), None)


class PCMixin:
    nuzlocke = None        # a live NuzlockeRun (agent.nuzlocke) in a Nuzlocke run; class default for runs without one
    # ── driving ──────────────────────────────────────────────────────────────
    def _pc_tile(self):
        self.tilemap.refresh()
        w = getattr(self.tilemap, "_width", 0) or 40
        h = getattr(self.tilemap, "_height", 0) or 40
        for y in range(h):
            for x in range(w):
                if self.tilemap.metatile_behavior(x, y) == PC_TILE_BEHAVIOR:
                    return x, y
        return None

    def _in_storage(self) -> bool:
        return self.mgba.read32(Addr.GMAIN_CALLBACK2) == STORAGE_CB2

    def _storage_cursor(self) -> tuple[int, int]:
        return self.mgba.read8(AREA_ADDR), self.mgba.read8(POS_ADDR)

    def _mcur(self) -> int:
        return self.mgba.read8(Addr.MENU_CURSOR)

    def _press(self, button: str, ticks: int = 50) -> None:
        self.mgba.hold(button, 8)
        self.mgba.tick(ticks)

    _PC_RETRYABLE = ("The PC didn't open the storage screen.", "Couldn't steer the PC menu to the requested mode.")

    def _pc_diag(self) -> str:
        """What the screen is, for an error message (a watched run's PC failed six times and nothing said why)."""
        try:
            return (f"callback {self.mgba.read32(Addr.GMAIN_CALLBACK2):#x}, context {self.reader.detect_context().name}, menu cursor {self._mcur()}, "
                    f"at {tuple(self.reader.read_player_pos())} in {place_name(self.reader.read_current_map())}")
        except Exception:
            return "screen unreadable"

    def _pc_backout(self) -> None:
        """Leave whatever PC / menu screen is up and get back to the free field (a failed open used to leave the 'Which PC?' menu showing, so the next call said 'open the PC from the overworld')."""
        self._pc_close()

    def _open_pc(self, mode: int = 1) -> str | None:
        """_open_pc_once with recovery: a failed open backs out of the menus and tries once more from scratch; a second failure says what the screen showed, and after two failed calls in a
        row tells the model to stop retrying (a watched run made ten PC calls, none worked, and it fumbled through the storage screen by hand). None on success, else an error message."""
        if self._in_storage():
            return None
        if self.reader.detect_context() != GameContext.OVERWORLD:        # a menu left open by an earlier failure: clear it before refusing
            self._pc_backout()
        err = self._open_pc_once(mode)
        if err in self._PC_RETRYABLE:
            self._pc_backout()
            err = self._open_pc_once(mode)
        if err is None:
            self._pc_fail_streak = 0
            return None
        if err in self._PC_RETRYABLE:
            diag = self._pc_diag()
            self._pc_backout()
            self._pc_fail_streak += 1
            err = f"{err} Tried twice and backed out (screen: {diag})."
            if self._pc_fail_streak >= 2:
                err += f" The PC has failed {self._pc_fail_streak} calls in a row — stop retrying: carry on and try again at another Pokémon Center later."
        return err

    def _open_pc_once(self, mode: int = 1) -> str | None:
        """Walk to the Center's PC and open SOMEONE'S PC → the storage screen in `mode` (0 WITHDRAW, 1 DEPOSIT,
        2 MOVE). The PC has two list menus: 'Which PC?' (first entry = SOMEONE'S PC) and the storage system menu
        (WITHDRAW / DEPOSIT / MOVE POKéMON / MOVE ITEMS / SEE YA!). Text in between is advanced with A. None on
        success, else an error message."""
        from knowledge.map_graph import MAP_KIND
        if self._in_storage():
            return None
        if self.reader.detect_context() != GameContext.OVERWORLD:
            return "Open the PC from the overworld inside a Pokémon Center."
        if MAP_KIND.get(self.reader.read_current_map()) != "pokecenter":
            center = self._nearest_center(("pokecenter",))              # not "Pokemon Center": from Pallet that is Mom's house, which heals but has no PC
            if center is None:
                return "No Pokémon Center is reachable from here."
            res = self._go_to(f"map:{center[0]},{center[1]}")
            if MAP_KIND.get(self.reader.read_current_map()) != "pokecenter":
                return f"Not at a Pokémon Center yet: {res}"
        pc = self._pc_tile()
        if pc is None:
            return "Couldn't find the PC in this Pokémon Center."
        px, py = pc
        self._walk_to(px, py + 1)
        if self.reader.read_player_pos() != (px, py + 1):
            return f"Couldn't reach the PC at ({px},{py})."
        self.mgba.tap("Up")
        self.mgba.tick(8)
        return self._pc_to_storage(mode)

    def _pc_to_storage(self, mode: int) -> str | None:
        """Press A through the PC dialogue to the storage screen, steering the storage-system menu (WITHDRAW / DEPOSIT / MOVE) onto `mode`.
        That menu is recognised by its SIZE — five entries, so sMenu.maxCursorPos (MENU_CURSOR + 2) is 4 — not by counting menus: the 'Which PC?' menu before it
        can read as no menu at all (a stale flag keeps the context on OVERWORLD), which used to make the storage menu 'menu #1', never steered, so A took the default
        WITHDRAW ('Can't take any more POKéMON.' with a full party) forever."""
        steered = False
        for _ in range(60):
            if self._in_storage():
                break
            if not steered and self.mgba.read8(Addr.MENU_CURSOR + 2) == 4 and self._menus.choice_live():
                for _k in range(6):
                    if self._mcur() == mode:
                        break
                    self._press("Down" if self._mcur() < mode else "Up", 30)
                if self._mcur() != mode:
                    return "Couldn't steer the PC menu to the requested mode."
                steered = True
            self.mgba.hold("A", 8)
            self.mgba.tick(70)
        self.mgba.tick(90)
        return None if self._in_storage() else "The PC didn't open the storage screen."

    def _pc_close(self) -> None:
        """Leave the storage screen and log off: B → 'Continue BOX operations?' → B (leaves) → the 'Which PC?' menu →
        B (LOG OFF) → back to the overworld."""
        for _ in range(8):
            if not self._in_storage():
                break
            self._press("B", 80)
        for _ in range(6):
            if self.reader.detect_context() == GameContext.OVERWORLD and not self._menus.choice_live():
                break
            self._press("B", 60)
        self._advance_to_control(tries=20)

    # ── cursor helpers (storage screen) ───────────────────────────────────────────
    def _grid_goto(self, pos: int) -> bool:
        """Move the box-grid cursor to slot `pos` (0-29 = col + 6·row), verifying every step."""
        for _ in range(4):                                    # get into the grid
            if self._storage_cursor()[0] == AREA_GRID:
                break
            self._press("Down", 50)
        if self._storage_cursor()[0] != AREA_GRID:
            return False
        for _ in range(40):
            area, cur = self._storage_cursor()
            if area != AREA_GRID:
                return False
            if cur == pos:
                return True
            cc, cr, tc, tr = cur % 6, cur // 6, pos % 6, pos // 6
            if cr != tr:
                self._press("Down" if cr < tr else "Up", 40)
            else:
                self._press("Right" if cc < tc else "Left", 40)
        return self._storage_cursor() == (AREA_GRID, pos)

    def _goto_box(self, box: int) -> bool:
        """Change the displayed box (cursor on the box-title row, Left/Right) until currentBox == box."""
        cur = self.reader.read_current_box()
        if cur is None:
            return False
        if cur == box:
            return True
        for _ in range(4):
            if self._storage_cursor()[0] == AREA_TITLE:
                break
            self._press("Up", 50)
        if self._storage_cursor()[0] != AREA_TITLE:
            return False
        for _ in range(16):
            cur = self.reader.read_current_box()
            if cur == box:
                return True
            fwd = (box - cur) % 14
            self._press("Right" if fwd <= 7 else "Left", 50)
        return self.reader.read_current_box() == box

    # ── the skills ───────────────────────────────────────────────────────────────────
    def _pc_boxes(self, detail: bool = False) -> str:
        """The stored Pokémon. Compact by default (per box: count and names with level); `detail` adds the
        'box:slot' reference, types, moves and which HMs they could learn. Boxed Pokémon keep no HP — they are as
        they were when stored, and a Pokémon Center heals them only once they are in the party."""
        boxes = self.reader.read_boxes()
        if not boxes:
            return "Your PC boxes are empty."
        by_box: dict = {}
        for m in boxes:
            by_box.setdefault(m["box"], []).append(m)
        cur = self.reader.read_current_box()
        lines = [f"{len(boxes)} Pokémon stored" + (f" (current box: {cur + 1})." if cur is not None else ".")]
        for b in sorted(by_box):
            if not detail:
                items = ", ".join(f"{m['nickname'] or m['species_name']} ({m['species_name']} L{m['level']})"
                                  if m['nickname'] else f"{m['species_name']} L{m['level']}" for m in by_box[b])
                lines.append(f"Box {b + 1} ({len(by_box[b])}/{BOX_SLOTS}): {items}")
                continue
            lines.append(f"Box {b + 1} ({len(by_box[b])}/{BOX_SLOTS}):")
            for m in by_box[b]:
                lines.append(self._pc_detail_line(m))
        if not detail:
            lines.append("(pc('list', detail=true) shows box:slot, types, moves and HM ability; pc('withdraw') takes a name or 'box:slot'.)")
        return "\n".join(lines)

    @staticmethod
    def _pc_detail_line(m: dict) -> str:
        from knowledge.leafgreen_data import POKEMON_TYPES
        from knowledge.tmhm import HM_MOVES, ITEM_HM01
        from knowledge.tmhm_learnsets import can_learn
        name = m["nickname"] or m["species_name"]
        types = "/".join(POKEMON_TYPES.get(m["species_name"].upper(), ())) or "?"
        hms = []
        for hm in ("Cut", "Surf", "Strength", "Flash", "Fly"):
            if can_learn(m["species_id"], ITEM_HM01 + HM_MOVES.index(hm)):
                hms.append(hm)
        moves = ", ".join(m["move_names"]) or "no moves"
        from knowledge.mon_quality import assess
        q = assess(m)
        grade = f", {q.grade} {q.score:.0%}" if q else ""
        return (f"  {m['box'] + 1}:{m['slot']} {name} ({m['species_name']} L{m['level']}, {types}{grade}) — {moves}"
                + (f" — can learn {'/'.join(hms)}" if hms else ""))

    # ── guards ───────────────────────────────────────────────────────────────────
    def _deposit_problem(self, party, i: int, force: bool = False) -> str | None:
        """Why party member `i` must not go into the PC right now, or None."""
        from knowledge.tmhm import HM_MOVE_NAMES
        mon = party[i]
        name = mon.nickname or mon.species_name
        if len(party) < 2:
            return "That's your only Pokémon — the PC won't take your last one."
        if not any(j != i and can_battle(p) for j, p in enumerate(party)):
            return f"{name} is your only Pokémon able to battle — the PC refuses to take it. Heal the others first."
        if not force:
            others = {m for j, p in enumerate(party) if j != i for m in (p.move_names or [])}
            unique = sorted(m for m in (mon.move_names or []) if m in HM_MOVE_NAMES and m not in others)
            if unique:
                return (f"{name} is your only Pokémon that knows {'/'.join(unique)} (an HM move you need for the "
                        "story). Teach it to someone else first, or pass force=true to deposit it anyway.")
        return None

    def _pc_deposit(self, who: str, force: bool = False, graveyard: bool = False) -> str:
        party = self.reader.read_party()
        i, err = self._pick_party(str(who), party)
        if i is None:
            return err
        name = party[i].nickname or party[i].species_name
        problem = self._deposit_problem(party, i, force)
        if problem:
            return problem
        # "Deposit in which BOX?" always opens on Box 1 (the decomp resets sDepositBoxId to 0 every time the storage
        # screen starts) and the game REFUSES a full box ("BOX is full") instead of moving on. So pick the first
        # box with room from the stored counts and steer the chooser there with Left/Right before confirming.
        counts: dict = {}
        for m in self.reader.read_boxes():
            counts[m["box"]] = counts.get(m["box"], 0) + 1
        target = pick_grave_box(counts) if graveyard else pick_deposit_box(counts, 0)
        if target is None:
            return f"All {BOX_COUNT} PC boxes are full ({BOX_COUNT * BOX_SLOTS} Pokémon) — release some before depositing."
        err = self._open_pc(mode=1)
        if err:
            return err
        try:
            for _ in range(8):
                if self._storage_cursor() == (AREA_PARTY, i):
                    break
                self._press("Down" if self._storage_cursor()[1] < i else "Up", 50)
            if self._storage_cursor() != (AREA_PARTY, i):
                return "Couldn't place the cursor on that party member."
            self._press("A", 70)                              # context menu: STORE first
            self._press("A", 100)                             # → "Deposit in which BOX?" (starts on Box 1)
            back = target > BOX_COUNT // 2
            for _ in range(BOX_COUNT - target if back else target):
                self._press("Left" if back else "Right", 40)
            self._press("A", 130)                             # confirm the chosen (non-full) box
            for _ in range(12):
                if len(self.reader.read_party()) == len(party) - 1:
                    break
                self.mgba.tick(30)
        finally:
            self._pc_close()
        if len(self.reader.read_party()) != len(party) - 1:
            return f"The deposit of {name} didn't go through (box {target + 1} had room) — try pc('deposit') again."
        where = f" into Box {target + 1}" + (" (the earlier boxes are full)" if target and not graveyard else "")
        from agent import events
        events.emit("pc", f"deposited {name}{where}")
        return f"Deposited {name}{where}. Party now: {self._party_names()}."

    def _pc_withdraw(self, who: str) -> str:
        boxes = self.reader.read_boxes()
        pick, why = resolve_boxed(who, boxes)
        if pick is None:
            return f"{why} {self._pc_boxes()}" if why.startswith(("No Pokémon", "Nothing")) else why
        if self.nuzlocke and self.nuzlocke.is_dead_pid(pick["personality"]):
            return f"NUZLOCKE: {pick['nickname'] or pick['species_name']} is dead. It stays in the graveyard."
        party = self.reader.read_party()
        if len(party) >= 6:
            return "Your party is full (6) — pc('deposit') one first, or use pc('swap')."
        name = pick["nickname"] or pick["species_name"]
        err = self._open_pc(mode=0)
        if err:
            return err
        try:
            if not self._goto_box(pick["box"]):
                return "Couldn't switch to that box."
            if not self._grid_goto(pick["slot"]):
                return "Couldn't place the cursor on that slot."
            self._press("A", 70)                              # context menu: WITHDRAW first
            self._press("A", 130)
            for _ in range(12):
                if len(self.reader.read_party()) == len(party) + 1:
                    break
                self.mgba.tick(30)
        finally:
            self._pc_close()
        if len(self.reader.read_party()) != len(party) + 1:
            return f"The withdrawal of {name} didn't go through — try pc('withdraw') again."
        from agent import events
        events.emit("pc", f"withdrew {name} (L{pick['level']}) from Box {pick['box'] + 1}")
        return f"Withdrew {name} (L{pick['level']}) from Box {pick['box'] + 1}. Party now: {self._party_names()}."

    def _pc_tool(self, action: str, pokemon: str = "", box_pokemon: str = "", detail: bool = False, force: bool = False) -> str:
        """pc(action, …) — the one front door over list / deposit / withdraw / swap."""
        action = action.lower().strip()
        if action == "list":
            return self._pc_boxes(detail)
        if action in ("deposit", "withdraw", "swap") and not pokemon:
            return f"pc('{action}') needs `pokemon`" + (" and `box_pokemon`." if action == "swap" else ".")
        if action == "deposit":
            return self._pc_deposit(pokemon, force)
        if action == "withdraw":
            return self._pc_withdraw(pokemon)
        if action == "swap":
            if not box_pokemon:
                return "pc('swap') needs `box_pokemon` too: the boxed Pokémon to bring out (species, nickname or 'box:slot')."
            return self._pc_swap(pokemon, box_pokemon, force)
        return "pc(action) is one of: list, deposit, withdraw, swap."

    def _pc_swap(self, party_mon: str, box_mon: str, force: bool = False) -> str:
        """Put a party member into the PC and take a boxed one out in its place. BOTH sides are resolved (and the
        deposit vetted) before anything is touched, and the withdrawal goes by the boxed Pokémon's exact
        box:slot — a name could match the Pokémon that was just deposited."""
        boxes = self.reader.read_boxes()
        pick, why = resolve_boxed(box_mon, boxes)
        if pick is None:
            return f"{why} Nothing was deposited." + (f" {self._pc_boxes()}" if why.startswith("No Pokémon") else "")
        if self.nuzlocke and self.nuzlocke.is_dead_pid(pick["personality"]):
            return f"NUZLOCKE: {pick['nickname'] or pick['species_name']} is dead. Nothing was deposited."
        party = self.reader.read_party()
        i, err = self._pick_party(str(party_mon), party)
        if i is None:
            return f"{err} Nothing was deposited."
        problem = self._deposit_problem(party, i, force)
        if problem:
            return problem + " Nothing was deposited."
        out = self._pc_deposit(str(i + 1), force)
        if not out.startswith("Deposited"):
            return out
        res = self._pc_withdraw(f"{pick['box'] + 1}:{pick['slot']}")
        if not res.startswith("Withdrew"):
            res += " (The deposit DID happen — your party is one short; call pc('withdraw') to finish the swap.)"
        return out + " " + res
