"""Hardware-free tests for game.menu.MenuDriver using a tiny scripted fake emulator.

The fake models the two things the driver depends on: a Start menu (row cursor +
action table) over the field, and a Yes/No box whose cursor clamps at the ends.
"""
from contextlib import contextmanager

import pytest

from game.constants import FLAG_SYS_ON_CYCLING_ROAD, Addr
from game.menu import MenuDriver, canonical_menu_name
from game.state import GameContext


class FakeEmu:
    """mode: 'field' | 'start' | 'yesno' | 'full' (full-screen menu)."""

    ORDER = [0, 1, 2, 3, 4, 5, 6]          # Pokedex..Exit

    def __init__(self):
        self.mode = "field"
        self.start = 0
        self.yn = 0

    # reader surface
    def detect_context(self):
        return {"field": GameContext.OVERWORLD, "text": GameContext.DIALOG_OPEN}.get(self.mode, GameContext.IN_MENU)

    # emulator surface
    def read8(self, a):
        return {Addr.START_MENU_COUNT: len(self.ORDER),
                Addr.START_MENU_CURSOR: self.start,
                Addr.MENU_CURSOR: self.yn if self.mode == "yesno" else self.start}.get(a, 0)

    def read32(self, a):
        if a == Addr.GMAIN_CALLBACK2:
            return Addr.CB2_OVERWORLD if self.mode in ("field", "start", "yesno") else 0x08107EB9
        return 0

    def read_range(self, a, n):
        return bytes(self.ORDER[:n]) if a == Addr.START_MENU_ORDER else bytes(n)

    def tick(self, n=1):
        pass

    def tap(self, b):
        if self.mode == "field" and b == "Start":
            self.mode = "start"
        elif self.mode == "start":
            if b == "Down":
                self.start = min(self.start + 1, len(self.ORDER) - 1)
            elif b == "Up":
                self.start = max(self.start - 1, 0)
            elif b == "B":
                self.mode = "field"
            elif b == "A":
                a = self.ORDER[self.start]
                self.mode = {4: "yesno", 6: "field"}.get(a, "full")
                self.yn = 0
        elif self.mode == "yesno":
            if b == "Down":
                self.yn = min(self.yn + 1, 1)
            elif b == "Up":
                self.yn = max(self.yn - 1, 0)
            elif b == "B":
                self.mode = "start"
            elif b == "A":
                self.mode = "field" if self.yn == 0 else "start"
        elif self.mode == "full" and b == "B":
            self.mode = "start"


def _driver():
    e = FakeEmu()
    return e, MenuDriver(e, e)


def test_names():
    assert canonical_menu_name("trainer card") == "Player"
    assert canonical_menu_name("Party") == "Pokemon"
    assert canonical_menu_name("nonsense") is None


def test_open_each_full_screen_menu():
    e, d = _driver()
    for name in ("Pokemon", "Bag", "Option", "Player", "Pokedex"):
        out = d.open_menu(name)
        assert e.mode == "full", (name, out)
        assert d.close_menus() == "Back on the field."


def test_cursor_moves_up_and_down():
    e, d = _driver()
    d.open_menu("Option")                  # row 5
    assert e.start == 5
    e.mode = "start"
    d.open_menu("Pokedex")                 # back up to row 0
    assert e.start == 0


def test_save_then_yes_and_no():
    e, d = _driver()
    assert "Save prompt" in d.open_menu("Save")
    assert e.mode == "yesno"
    assert d.answer_prompt("no").startswith("Answered NO")
    assert e.mode == "start"
    d.open_menu("Save")
    e.yn = 1                               # cursor parked on NO
    assert d.answer_prompt("yes").startswith("Answered YES")
    assert e.mode == "field"


def test_exit_closes_menu():
    e, d = _driver()
    d.open_menu("Exit")
    assert e.mode == "field"


def test_unknown_menu_and_prompt_without_box():
    e, d = _driver()
    assert "Unknown menu" in d.open_menu("foo")
    assert d.answer_prompt("yes") == "No prompt is open."


def test_choice_live_restores_cursor():
    e, d = _driver()
    e.mode = "yesno"
    e.yn = 1                               # clamped end: must still detect + restore
    assert d.choice_live() is True
    assert e.yn == 1
    e.yn = 0
    assert d.choice_live() is True
    assert e.yn == 0


class TextBoxEmu(FakeEmu):
    """A map script's text box on the field callback: the context reads IN_MENU (stale menu byte + fade), a script is running, there is no Start-menu task, and — like the
    Running Shoes hand-over in Pewter — B does nothing: only A advances it."""

    def __init__(self, boxes=2, start_menu_task=False):
        super().__init__()
        self.mode, self.boxes, self.start_menu_task, self.presses = "text", boxes, start_menu_task, []

    def detect_context(self):
        return GameContext.OVERWORLD if self.boxes == 0 else GameContext.IN_MENU if self.start_menu_task else GameContext.DIALOG_OPEN

    def read32(self, a):
        return Addr.CB2_OVERWORLD if a == Addr.GMAIN_CALLBACK2 else 0

    def read8(self, a):
        return 0

    def read_range(self, a, n):
        if a == Addr.TASKS_BASE and self.start_menu_task:
            return Addr.START_MENU_TASK.to_bytes(4, "little") + bytes([1]) + bytes(n - 5)
        return bytes(n)

    def tap(self, b):
        self.presses.append(b)
        if b == "A" and self.boxes:
            self.boxes -= 1


def test_close_menus_presses_a_through_a_scripted_text_box_that_ignores_b():
    e = TextBoxEmu()
    d = MenuDriver(e, e)
    assert d.close_menus() == "Back on the field."
    assert e.boxes == 0 and "A" in e.presses                                                   # advanced with A, not B


def test_the_menu_hint_points_at_advance_dialog_for_a_text_box_but_not_for_the_start_menu():
    e = TextBoxEmu()
    assert "advance_dialog" in MenuDriver(e, e).describe()
    s = TextBoxEmu(start_menu_task=True)
    assert "Start-menu row" in MenuDriver(s, s).describe() and "advance_dialog" not in MenuDriver(s, s).describe()


def test_the_menu_hint_for_a_choice_is_not_about_the_start_menu():
    e = FakeEmu()
    e.mode = "yesno"
    said = MenuDriver(e, e).describe()
    assert "answer_prompt" in said and "Start-menu" not in said


class ClosingBox(FakeEmu):
    """An NPC's last text box, already closing: it still reads DIALOG_OPEN, and is gone two presses later. On the field an A talks to the NPC again (the Route 4 tutor)."""

    def __init__(self):
        super().__init__()
        self.mode, self.left, self.talks = "text", 2, 0

    def read_range(self, a, n):
        return bytes(n)

    def tap(self, b):
        if self.mode == "text":
            self.left -= 1
            if self.left <= 0:
                self.mode = "field"
        elif b == "A":
            self.mode, self.left, self.talks = "text", 2, self.talks + 1


@pytest.mark.parametrize("call,done", [("advance_dialog", "back on the field"), ("close_menus", "Back on the field")])
def test_a_box_that_closes_while_it_is_probed_is_not_reopened(call, done):
    emu = ClosingBox()
    driver = MenuDriver(emu, emu)
    out = getattr(driver, call)()
    assert done in out and emu.talks == 0, out


class SignTrapEmu(FakeEmu):
    """A sign the Cycling Road rolled the bike into: A and B page through it and it opens again at once; only a sideways press leaves."""

    def __init__(self, on_the_road=True, free_side="Left"):
        super().__init__()
        self.mode, self.on_the_road, self.free_side, self.presses, self.held = "text", on_the_road, free_side, [], []

    def read_flag(self, flag):
        return flag == FLAG_SYS_ON_CYCLING_ROAD and self.on_the_road

    @contextmanager
    def holding(self, button):
        self.held.append(button)
        yield
        self.held.pop()

    def tap(self, b):
        self.presses.append((b, tuple(self.held)))
        if b == self.free_side:
            self.mode = "field"


@pytest.mark.parametrize("free_side", ["Left", "Right"])
def test_a_sign_the_cycling_road_rolled_into_is_left_by_a_sideways_step(free_side):
    for call in ("advance_dialog", "close_menus"):
        e = SignTrapEmu(free_side=free_side)
        getattr(MenuDriver(e, e), call)()
        assert e.mode == "field" and (free_side, ("B",)) in e.presses, (call, e.presses)          # braked, so it is one tile
        assert not any(b in ("A", "Up", "Down") for b, _ in e.presses)


def test_dialogue_off_the_cycling_road_gets_no_sideways_press():
    e = SignTrapEmu(on_the_road=False)
    MenuDriver(e, e).advance_dialog(max_presses=3)
    assert [b for b, _ in e.presses] == ["A", "A", "A"]

