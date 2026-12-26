"""Which screen is it? Golden register vectors for detect_context: a warp (#402), a scene or an animation is never a menu, whatever an earlier menu left in MENU_OPEN."""
import pytest

from conftest import FakeClient
from game.constants import Addr
from game.memory_reader import LeafGreenReader
from game.state import GameContext

FIELD, LOAD = Addr.CB2_OVERWORLD, Addr.CB2_MAP_LOAD


def _ctx(cb2, menu, locked, script=Addr.SCRIPT_IDLE, tasks=()):
    fc = FakeClient()
    fc.set32(Addr.GMAIN_CALLBACK2, cb2)
    fc.set8(Addr.MENU_OPEN, menu)
    fc.set8(Addr.FIELD_LOCKED, locked)
    fc.set8(Addr.SCRIPT_STATUS, script)
    for i, func in enumerate(tasks):                       # gTasks: func u32, isActive u8 at +4
        base = Addr.TASKS_BASE + i * Addr.TASK_STRIDE
        fc.set32(base, func)
        fc.set8(base + 4, 1)
    return LeafGreenReader(fc, decrypt=False).detect_context()


def test_the_map_load_callbacks_are_a_transition_whatever_the_menu_byte_says():
    for cb2 in Addr.CB2_MAP_LOAD_SET:
        for menu in (0, 1, 252):
            assert _ctx(cb2, menu, 0) == GameContext.TRANSITIONING and _ctx(cb2, menu, 1) == GameContext.TRANSITIONING


def test_a_warp_fade_with_a_stale_menu_byte_is_a_transition_not_a_menu():
    for task in Addr.WARP_TASKS:
        assert _ctx(FIELD, 1, 1, tasks=(task,)) == GameContext.TRANSITIONING
        assert _ctx(FIELD, 252, 1, tasks=(0x0806E811, task)) == GameContext.TRANSITIONING          # (other field tasks are running too)


def test_the_start_menu_is_still_a_menu_even_during_a_warp_task():
    assert _ctx(FIELD, 1, 1, tasks=(Addr.START_MENU_TASK,)) == GameContext.IN_MENU
    assert _ctx(FIELD, 1, 1, tasks=(Addr.START_MENU_TASK, Addr.WARP_TASKS[0])) == GameContext.IN_MENU       # the menu task wins


def test_every_menu_task_is_a_menu_even_inside_a_script():
    for task in Addr.MENU_TASKS:
        for menu in (0, 1, 226):                            # the byte says nothing on the field
            assert _ctx(FIELD, menu, 1, script=1, tasks=(0x0806E811, task)) == GameContext.IN_MENU


@pytest.mark.parametrize("menu", [0, 1, 2, 226])
def test_a_locked_player_without_a_menu_task_is_a_scene_or_an_animation(menu):
    """Seen live on random walks: a trainer walking up, a door, a field move. With the stale byte each of them was reported as an open menu."""
    text, door, cut = 0x08069371, 0x0805B029, 0x08086965
    for running in (0, 1):
        assert _ctx(FIELD, menu, 1, script=running, tasks=(text,)) == GameContext.DIALOG_OPEN
        assert _ctx(FIELD, menu, 1, script=running) == GameContext.DIALOG_OPEN
    for task in (door, cut):
        assert _ctx(FIELD, menu, 1, tasks=(task,)) == GameContext.TRANSITIONING
    assert _ctx(FIELD, menu, 0) == GameContext.OVERWORLD


def test_a_full_screen_menu_is_still_a_menu_and_a_battle_is_a_battle():
    assert _ctx(0x08088331, 1, 1) == GameContext.IN_MENU                            # a full-screen screen's own callback + the menu byte
    assert _ctx(0x08088331, 0, 0) == GameContext.TRANSITIONING
    assert _ctx(Addr.CB2_BATTLE, 1, 1) == GameContext.IN_BATTLE


pytest.importorskip("game.mgba_core", exc_type=ImportError)
