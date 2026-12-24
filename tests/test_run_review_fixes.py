"""Fixes from reviewing the 2026-12-21 run log: a battle handed back before the send-out, the Bag read as a transition, and two missing names."""
import pytest

from conftest import FakeClient
from game.constants import Addr
from game.memory_reader import LeafGreenReader
from game.state import GameContext
from knowledge.shopping import item_label

pytest.importorskip("openai")
from agent.lm_studio_client import AgentClient  # noqa: E402


def _handoff(name, *, was_in_battle, in_battle=True, main_func=0, ctrl=0):
    fc = FakeClient()
    fc.set32(Addr.BATTLE_MAIN_FUNC, main_func)
    fc.set32(Addr.BATTLE_CTRL_FUNC, ctrl)
    client = AgentClient.__new__(AgentClient)
    client.mgba = fc
    presses = []

    def advance():
        presses.append("A")
        if len(presses) == 3:                       # the intro text ends and the engine asks for a choice
            fc.set32(Addr.BATTLE_MAIN_FUNC, Addr.BATTLE_MAIN_ACTION_SELECT)

    client._in_battle = lambda: in_battle
    client._battle_advance = advance
    client._settle_new_battle(name, was_in_battle)
    return len(presses)


def test_a_battle_that_began_during_a_tool_call_is_played_to_its_first_turn():
    assert _handoff("quest", was_in_battle=False) == 3
    # the controller func can read "at the menu" while the intro text is still up: it is not the test
    assert _handoff("quest", was_in_battle=False, ctrl=Addr.CTRL_CHOOSE_ACTION) == 3


@pytest.mark.parametrize("kwargs", [dict(was_in_battle=True), dict(was_in_battle=False, in_battle=False),
                                    dict(was_in_battle=False, main_func=Addr.BATTLE_MAIN_ACTION_SELECT)])
def test_nothing_is_pressed_mid_battle_on_the_field_or_at_a_turn(kwargs):
    assert not _handoff("quest", **kwargs)


def test_the_models_own_button_presses_are_left_alone():
    assert not _handoff("press_button", was_in_battle=False)


def test_the_bag_is_still_a_menu_once_its_cursor_clears_the_menu_byte():
    for cb2 in Addr.FULLSCREEN_MENU_CB2:
        fc = FakeClient()
        fc.set32(Addr.GMAIN_CALLBACK2, cb2)
        fc.set8(Addr.SCREEN_FADE, 1)
        assert LeafGreenReader(fc, decrypt=False).detect_context() == GameContext.IN_MENU


def test_treasure_has_a_name():
    assert item_label(110) == "Nugget"
    assert item_label(9999) == "item #9999"


def test_every_real_item_has_a_name():
    """quest rewards were reported as "item #69" and "item #200"."""
    assert (item_label(69), item_label(200), item_label(187)) == ("PP Up", "Leftovers", "King's Rock")
    assert item_label(103) == "Tiny Mushroom"          # the name used elsewhere still wins


def test_digletts_cave_is_a_destination():
    from knowledge.navigation import MAP_NAMES
    assert MAP_NAMES[(1, 37)] == "Diglett's Cave"
