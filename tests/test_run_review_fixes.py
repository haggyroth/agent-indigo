"""Fixes from reviewing the 2026-12-21 run log: a battle handed back before the send-out, the Bag read as a transition, and two missing names."""
import pytest

from conftest import FakeClient
from game.constants import Addr
from game.memory_reader import LeafGreenReader
from game.state import GameContext
from knowledge.shopping import item_label

pytest.importorskip("openai")
from agent.lm_studio_client import AgentClient  # noqa: E402


def _handoff(name, *, was_in_battle, in_battle=True, ctrl=0x0802F731):
    fc = FakeClient()
    fc.set32(Addr.BATTLE_CTRL_FUNC, ctrl)
    client = AgentClient.__new__(AgentClient)
    client.mgba = fc
    settled = []
    client._in_battle = lambda: in_battle
    client._battle_settle = lambda steps=150: settled.append(steps)
    client._settle_new_battle(name, was_in_battle)
    return bool(settled)


def test_a_battle_that_began_during_a_tool_call_is_settled_before_the_model_reads_it():
    assert _handoff("quest", was_in_battle=False)


@pytest.mark.parametrize("kwargs", [dict(was_in_battle=True), dict(was_in_battle=False, in_battle=False),
                                    dict(was_in_battle=False, ctrl=Addr.CTRL_CHOOSE_ACTION)])
def test_nothing_is_pressed_mid_battle_on_the_field_or_at_a_menu(kwargs):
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


def test_digletts_cave_is_a_destination():
    from knowledge.navigation import MAP_NAMES
    assert MAP_NAMES[(1, 37)] == "Diglett's Cave"
