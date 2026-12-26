"""What a tool leaves behind and says next, in the four cases the second set of 20-step sample runs (2026-12-26) showed."""
import json

import pytest

from game.constants import Addr
from game.state import GameContext

ELIXIR_FLAG, MANSION_B1F = 1033, (1, 62)                       # the Elixir buried at (35,5) in the Pokémon Mansion's basement
HIDEOUT_B4F, FLAG_POSTER, FLAG_LIFT, LIFT_KEY, FLAG_B1F_GRUNT = (1, 45), 0x26D, 0x2A5, 356, 0x500 + 362


def _call(live, name, **args):
    return str(live.c._execute(name, json.dumps(args)))


def _battle_facing_the_item(live):
    """A wild battle met on the tile above the Elixir, looking at it."""
    live.load("threemon")
    live.patch_mon(0, level=60)
    live.heal_hp()
    live.warp_to(MANSION_B1F, 35, 3)
    for _ in range(400):
        live.set_flag(ELIXIR_FLAG, False)
        live.m.hold("Down" if live.r.read_player_pos()[1] == 3 else "Up", 16)
        live.m.tick(10)
        if live.m.read32(Addr.GMAIN_CALLBACK2) != Addr.CB2_OVERWORLD:
            if tuple(live.r.read_player_pos()) == (35, 4) and live.r.read_player_facing() == "Down":
                live.m.tick(300)
                return
            live.warp_to(MANSION_B1F, 35, 3)
    pytest.fail("no battle started beside the item")


def test_an_escape_presses_nothing_on_the_field(live, tmp_path):
    """The A that closed "Got away safely!" came after the field was back: it took the item the player was facing and left its text box open, unreported."""
    _battle_facing_the_item(live)
    state = str(tmp_path / "battle.ss1")
    live.m.save_state_file(state)
    escapes = 0
    for wait in range(0, 40, 3):
        live.m.load_state_file(state)
        live.m.tick(wait)
        if not _call(live, "flee_battle").startswith("Got away"):
            continue
        escapes += 1
        assert live.r.detect_context() == GameContext.OVERWORLD
        live.m.tick(60)
        assert live.r.detect_context() == GameContext.OVERWORLD and not live.r.read_flag(ELIXIR_FLAG)
    assert escapes >= 3


def test_a_tool_for_the_field_says_which_screen_is_in_the_way(live):
    live.load("threemon")
    live.warp_to(MANSION_B1F, 35, 4)
    live.set_flag(ELIXIR_FLAG, False)
    if live.r.read_player_facing() != "Down":
        live.m.hold("Down", 3)                                  # 3 frames only turn
        live.m.tick(12)
    live.m.hold("A", 20)
    live.m.tick(60)
    assert live.r.detect_context() == GameContext.DIALOG_OPEN
    assert _call(live, "pick_up_items").startswith("Can only pick up items while walking around. A text box is open: call advance_dialog() first.")


def _giovannis_half(live, grunt_beaten):
    live.load("post_surge")
    live.defeat_all_trainers()
    live.set_flag(FLAG_B1F_GRUNT, grunt_beaten)
    live.set_flag(FLAG_POSTER)
    live.set_flag(FLAG_LIFT)
    live.give_key_item(LIFT_KEY)
    live.warp_to(HIDEOUT_B4F, 20, 24)


def test_heal_finds_its_way_out_of_giovannis_half_too(live):
    """It answered "Can't get to Saffron City Pokémon Center yet: Saffron City's gate guards want Tea"."""
    _giovannis_half(live, False)
    live.m.write16(Addr.PARTY_DATA + 0x56, 5)                    # the lead's HP
    assert live.r.read_party()[0].current_hp == 5
    out = _call(live, "heal")
    assert out.startswith("Healed the party"), out


@pytest.mark.parametrize("grunt_beaten", [False, True])
@pytest.mark.parametrize("dest", ["Celadon City", "Rocket Hideout B2F", "Rocket Hideout B3F"])
def test_go_to_rides_the_lift_out_of_giovannis_half_of_the_hideout(live, dest, grunt_beaten):
    _giovannis_half(live, grunt_beaten)
    out = ""
    for _ in range(6):
        out = _call(live, "go_to", destination=dest, force=True)
        if out.startswith("Arrived"):
            break
    assert out.startswith(f"Arrived at {dest}"), out


def test_a_shop_trip_cut_short_says_to_call_shop_again(live):
    """It said "call go_to('map:12,7')": a map number, and not what the trip was for."""
    live.load("threemon")
    live.set_money(50000)
    for _ in range(6):
        out = _call(live, "shop", item="Super Potion", quantity=2)
        if live.r.detect_context() == GameContext.IN_BATTLE:
            assert "then call shop(item='Super Potion', quantity=2) to continue" in out, out
            return
        live.load("threemon")
        live.set_money(50000)
        live.warp_to(MANSION_B1F, 20, 24)
    pytest.fail(f"no battle on the way: {out}")
