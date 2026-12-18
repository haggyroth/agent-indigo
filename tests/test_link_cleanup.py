"""TwoCoreLink.with_partner must not leave a half-built pair behind when the settle run stalls (#468). Hardware-free: the compiled link module and the emulator are faked."""
import sys
from types import SimpleNamespace

import pytest


class FakeLib:
    def __init__(self):
        self.created = False
        self.attached = 0
        self.destroyed = 0

    def link_create(self):
        if self.created:
            return 1
        self.created = True
        return 0

    def link_attach(self, h):
        self.attached += 1
        return self.attached - 1

    def link_destroy(self):
        self.created = False
        self.attached = 0
        self.destroyed += 1

    def link_run_keys(self, *a):
        return 0


class FakeClient:
    def __init__(self, *a, **k):
        self._h = object()
        self.closed = False

    def load_state_file(self, path):
        return True

    def close(self):
        self.closed = True


@pytest.fixture
def world(monkeypatch):
    lib = FakeLib()
    monkeypatch.setitem(sys.modules, "game._mgba_link", SimpleNamespace(lib=lib))
    monkeypatch.setitem(sys.modules, "game.mgba_core", SimpleNamespace(NativeMGBAClient=FakeClient))
    from game import link
    return lib, link


def test_a_stalled_settle_run_closes_the_pair(world, monkeypatch):
    lib, link = world
    main = FakeClient()
    monkeypatch.setattr(link.TwoCoreLink, "run", lambda self, *a, **k: (_ for _ in ()).throw(link.LinkError("stalled")))
    with pytest.raises(link.LinkError, match="stalled"):
        link.TwoCoreLink.with_partner(main, "rom.gba", "partner.ss1")
    assert lib.destroyed == 1 and not lib.created                        # the lockstep is gone: a later link can be created
    assert "run_frames" not in main.__dict__                             # the main client steps on its own again
    assert not main.closed                                               # …and is not closed: it is the main runtime's core


def test_a_later_link_works_after_a_stalled_one(world, monkeypatch):
    lib, link = world
    main = FakeClient()
    real_run = link.TwoCoreLink.run
    monkeypatch.setattr(link.TwoCoreLink, "run", lambda self, *a, **k: (_ for _ in ()).throw(link.LinkError("stalled")))
    with pytest.raises(link.LinkError):
        link.TwoCoreLink.with_partner(main, "rom.gba", "partner.ss1")
    monkeypatch.setattr(link.TwoCoreLink, "run", real_run)
    pair = link.TwoCoreLink.with_partner(main, "rom.gba", "partner.ss1")      # was: "a link already exists in this process"
    assert lib.created and main.__dict__.get("run_frames") is not None
    pair.close()
    assert not lib.created and "run_frames" not in main.__dict__


# ── a link failure leaves evidence (#487) ───────────────────────────────────────────────────────────────────────

class FakeCore:
    def __init__(self, cb):
        self.cb = cb

    def read32(self, a):
        return self.cb

    def save_state_file(self, path):
        open(path, "wb").write(b"state")
        return True

    def framebuffer_png(self):
        return b"\x89PNG"


def test_a_failure_writes_both_cores_state_screens_and_the_last_key_steps(world, monkeypatch, tmp_path):
    _lib, link = world
    monkeypatch.setattr(link, "FAILURE_DIR", tmp_path)
    pair = SimpleNamespace(clients=[FakeCore(0x8137ec1), FakeCore(0x804d639)], maps=lambda: [(5, 5), (5, 5)], frame_counters=lambda: [10, 12],
                           sio_modes=lambda: [2, 2], history=[(1, 1, 6, 24), (0, 0, 0, 30)])
    err = link._failure(pair, "the trade screen did not close")
    assert isinstance(err, link.LinkError) and "evidence:" in str(err)
    (d,) = list(tmp_path.iterdir())
    assert sorted(p.name for p in d.iterdir()) == ["core0.png", "core0.ss1", "core1.png", "core1.ss1", "notes.txt"]
    notes = (d / "notes.txt").read_text()
    assert "0x8137ec1" in notes and "0x804d639" in notes and "(1, 1, 6, 24)" in notes


def test_capturing_evidence_never_hides_the_original_failure(world, monkeypatch, tmp_path):
    _lib, link = world
    monkeypatch.setattr(link, "FAILURE_DIR", tmp_path)
    err = link._failure(SimpleNamespace(clients=[object()]), "the trade never finished")          # a pair that cannot be inspected
    assert isinstance(err, link.LinkError) and str(err).startswith("the trade never finished")


# ── leaving the trade room reads each core's screen instead of replaying a script (#487) ──────────────────────────

class MenuCore:
    def __init__(self, callback2, ptr, callback_id=0, cursor=0):
        self.mem = {0x030030F4: callback2, 0x02031DA8: ptr}
        self.cb, self.cur = callback_id, cursor
        self.ptr = ptr

    def read32(self, a):
        return self.mem.get(a, 0)

    def read8(self, a):
        return {self.ptr + 0x6F: self.cb, self.ptr + 0x35: self.cur}[a]


def test_the_trade_menu_state_is_read_only_while_the_trade_screen_is_up(world):
    _lib, link = world
    assert link.trade_menu_state(MenuCore(link.CB2_TRADE_SCREEN, 0x02002D60, 4, 12)) == (4, 12)
    assert link.trade_menu_state(MenuCore(link.CB2_OVERWORLD, 0x02002D60)) is None           # the pointer is not cleared after the screen: callback2 decides
    assert link.trade_menu_state(MenuCore(link.CB2_TRADE_SCREEN, 0)) is None                  # unreadable pointer
    assert link.trade_menu_state(MenuCore(link.CB2_TRADE_SCREEN, 0xFFFFFFFF)) is None


@pytest.mark.parametrize("state,own,other,key", [
    (None, 2, 2, "0"),                                    # not on the trade screen: leave it alone
    ((0, 12), 2, 2, "A"),                                 # main menu, Cancel selected: open "Cancel trade?"
    ((0, 0), 2, 2, "UP"),                                 # main menu, slot 0 with two Pokémon each: UP wraps to Cancel (DOWN would too; the shortest-path search tries UP first)
    ((0, 1), 2, 2, "UP"),
    ((0, 7), 2, 2, "UP"),                                 # the partner's side: UP from slot 7 reaches Cancel
    ((1, 0), 2, 2, "B"),                                  # the SUMMARY / TRADE menu is open: back out
    ((2, 0), 2, 2, "B"),                                  # the summary screen is showing: back out
    ((3, 0), 2, 2, "B"),                                  # a trade confirmation prompt
    ((4, 12), 2, 2, "A"),                                 # "Cancel trade?": YES
    ((8, 12), 2, 2, "A"),                                 # the partner cancelled alone: A returns to the main menu
    ((5, 12), 2, 2, "0"),                                 # waiting for the partner
])
def test_each_core_gets_the_one_key_its_own_screen_needs(world, state, own, other, key):
    _lib, link = world
    want = {"0": 0, "A": link.A, "B": link.B, "UP": link.UP, "DOWN": link.DOWN}[key]
    assert link._leave_key(state, own, other) == want


def test_from_any_cursor_position_the_steering_reaches_cancel(world):
    """Following _leave_key one key at a time (through the game's own cursor table) ends on Cancel from every starting slot, for several party sizes."""
    _lib, link = world
    keys = (link.UP, link.DOWN, link.LEFT, link.RIGHT)
    for own in (1, 2, 3, 6):
        for other in (1, 2, 5):
            active = {i for i in range(6) if i < own} | {6 + i for i in range(6) if i < other} | {12}
            for start in sorted(active):
                pos = start
                for _ in range(30):
                    key = link._leave_key((link.CB_MAIN_MENU, pos), own, other)
                    if key == link.A:
                        break
                    pos = next((d for d in link._CURSOR_MOVES[pos][keys.index(key)] if d in active), 0)
                assert pos == link._CANCEL, (own, other, start)


def test_link_frames_go_through_the_clients_frame_stepper_accounting():
    """The pair's run replaces the client's own stepper, so a link (trade_evolve / link_trade) was invisible to the skill's frame budget and to the run log's frame count."""
    from game.link import TwoCoreLink
    from game.watchdog import FrameWatchdog, SkillBudgetExceeded
    pair = TwoCoreLink.__new__(TwoCoreLink)
    main = SimpleNamespace(frame_count=100, watchdog=FrameWatchdog(max_frames=50, stall_frames=10_000))
    pair.clients, pair.history = [main, SimpleNamespace()], __import__("collections").deque(maxlen=40)
    pair._link = SimpleNamespace(link_run_keys=lambda *a: 0)
    pair.press(0, 0, hold=6, rest=24)
    assert main.frame_count == 130 and main.watchdog.frames == 30
    with pytest.raises(SkillBudgetExceeded):
        pair.press(0, 0, hold=6, rest=24)                      # 60 > the 50-frame cap


def test_a_second_core_that_fails_to_load_closes_the_first(world, monkeypatch):
    """TwoCoreLink(rom_path=...) built both cores in one comprehension: the second failing dropped the first, never closed (a native core leaked), and the lockstep had to be torn down too."""
    lib, link = world
    made = []

    class Flaky(FakeClient):
        def __init__(self, *a, **k):
            if made:
                raise OSError("second core would not load")
            super().__init__()
            made.append(self)

    monkeypatch.setitem(sys.modules, "game.mgba_core", SimpleNamespace(NativeMGBAClient=Flaky))
    with pytest.raises(OSError, match="second core"):
        link.TwoCoreLink(rom_path="rom.gba")
    assert len(made) == 1 and made[0].closed
    assert lib.destroyed == 1 and not lib.created
