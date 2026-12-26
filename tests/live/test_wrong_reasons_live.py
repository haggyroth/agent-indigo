"""The reasons tools give when something else happened: each case is one that a 20-step sample run (2026-12-25) showed the model."""
import pytest

from agent import events
from game.constants import Addr
from game.state import GameContext

ROLLOUT, WHIRLWIND, TACKLE = 205, 18, 33


def _call(live, name, **args):
    import json
    return str(live.c._execute(name, json.dumps(args)))


def _battle_with(live, *moves):
    live.load("threemon")
    live.patch_mon(0, moves=(*moves, 0, 0, 0)[:4], pps=(30, 30, 30, 30))
    assert live.wild_battle()
    _call(live, "advance_dialog")
    assert live.r.detect_context() == GameContext.IN_BATTLE


def test_a_switch_that_comes_after_the_battle_was_won_says_so_and_does_not_walk(live):
    """Rollout goes on by itself: it won the battle while the party menu was being opened. The call pressed Down across Route 7 (11 tiles) looking for Raichu's row."""
    for attempt in range(6):
        _battle_with(live, ROLLOUT)
        live.m.tick(attempt * 7)
        _call(live, "use_move", move="Rollout")
        if live.r.detect_context() == GameContext.IN_BATTLE and live.r.read_enemy_lead().current_hp > 0:
            live.set_foe_hp(1)
            at = tuple(live.r.read_player_pos())
            out = _call(live, "switch_pokemon", target="2")
            if live.r.detect_context() == GameContext.OVERWORLD:
                assert out.startswith("No switch was made: the battle ended first (won)."), out
                assert tuple(live.r.read_player_pos()) == at, "the switch walked the player"
                return
    pytest.fail("Rollout never won the battle during the switch")


def test_a_battle_that_whirlwind_ends_is_not_called_a_teleport(live):
    _battle_with(live, WHIRLWIND)
    for _ in range(4):
        _call(live, "use_move", move="Whirlwind")
        if live.r.detect_context() == GameContext.OVERWORLD:
            break
    assert live.m.read8(Addr.BATTLE_OUTCOME) == Addr.B_OUTCOME_PLAYER_TELEPORTED
    assert events.recent("battle_end")[-1]["text"].startswith("broken off vs"), events.recent("battle_end")


def test_an_item_is_not_out_of_reach_because_a_wild_battle_started(live):
    """Viridian Forest: the Kakuna on the way was reported as "couldn't reach the item at (49,60)"."""
    for attempt in range(12):
        live.load("threemon")
        live.warp_to((1, 0), 39, 53)
        live.c.run_mode = "completionist"
        live.m.tick(attempt * 13)
        out = _call(live, "pick_up_items")
        if live.r.detect_context() == GameContext.IN_BATTLE:
            assert "battle started before you got to the item" in out and "couldn't reach" not in out, out
            assert _call(live, "walk_to", x=49, y=60).startswith("You're in a battle")
            return
    pytest.fail("no wild battle on the way in 12 tries")


def test_hidden_items_that_cannot_be_reached_say_why(live):
    live.load("threemon")
    live.warp_to((3, 22), 87, 15)
    live.repel()
    live.c.run_mode = "completionist"
    out = _call(live, "pick_up_items")
    for left in [p for p in out.split("couldn't reach the item at ")[1:]]:
        assert left.split(")", 1)[1].startswith(": "), out
    print(out)
