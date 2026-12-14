"""The completionist long tail on the real game (#357): the roaming beast, naming a ball, Selphy, the photo printer, Berry Forest and the Sevii destinations.
The walking, the doors and the scripted scenes are the real thing; the story state each one starts from is staged."""
import json

import pytest

from agent import ra
from game.constants import Addr
from game.state import GameContext
from live import sweep_stage
from live.sweep_stage import post_story_team

MASTER_BALL, ULTRA_BALL = 1, 2


def _balls(live, balls) -> None:
    """Stage: the Poké Balls pocket holds exactly [(item id, quantity)]."""
    sb1 = live.m.read32(Addr.SAVEBLOCK1_PTR)
    k16 = live.r._encryption_key() & 0xFFFF
    for i in range(Addr.BALLS_SLOTS):
        item, qty = balls[i] if i < len(balls) else (0, 0)
        live.m.write16(sb1 + Addr.BALLS_OFFSET + 4 * i, item)
        live.m.write16(sb1 + Addr.BALLS_OFFSET + 4 * i + 2, qty ^ k16)


def _roamer(live, species: int = 243, hp: int = 150) -> None:
    """Stage: the Network Machine is linked and `species` is out in Kanto (struct Roamer in SaveBlock1), starting on Route 1."""
    live.set_flag(0x844)
    base = live.m.read32(Addr.SAVEBLOCK1_PTR) + Addr.ROAMER_OFFSET
    live.m.write32(base, 0x12345678)
    live.m.write32(base + 4, 0x9ABCDEF0)
    live.m.write16(base + 8, species)
    live.m.write16(base + 0xA, hp)
    live.m.write8(base + 0xC, 50)
    live.m.write8(base + 0xD, 0)
    live.m.write8(base + 0x13, 1)
    live.m.write8(Addr.ROAMER_LOCATION, 3)
    live.m.write8(Addr.ROAMER_LOCATION + 1, 19)


def _call(live, tool: str, **args) -> str:
    return live.c._execute(tool, json.dumps(args))


def test_the_roaming_beast_is_hunted_down_and_caught_with_a_named_ball(live):
    live.load("post_hof")
    _roamer(live)
    _balls(live, [(MASTER_BALL, 1), (ULTRA_BALL, 5)])
    live.warp_to((3, 24), 19, 14)
    out = ""
    for _ in range(10):
        live.heal_hp()
        out = _call(live, "quest", name="roamer")
        if live.r.detect_context() == GameContext.IN_BATTLE and live.c._wild_roamer():
            break
    assert live.r.detect_context() == GameContext.IN_BATTLE and "ROAMING BEAST" in out, out
    assert live.r.read_enemy_lead().species_id == 243

    out = _call(live, "catch", ball="Master Ball")
    assert live.r.read_dex_owned_national(243), out
    assert dict(live.r.read_balls_pocket()) == {ULTRA_BALL: 5}, out          # the Master Ball was thrown, nothing else
    assert "already caught Raikou" in _call(live, "quest", name="roamer")


def test_the_master_ball_is_never_thrown_unless_it_is_named(live):
    live.load("post_hof")
    _balls(live, [(MASTER_BALL, 1)])
    assert live.wild_battle()
    out = _call(live, "catch")
    assert "Master Ball" in out and dict(live.r.read_balls_pocket()) == {MASTER_BALL: 1}, out
    assert live.r.detect_context() == GameContext.IN_BATTLE


def test_selphy_walks_home_and_takes_what_she_asked_for(live):
    live.load("post_hof")
    live.set_flag(0x093)                                                     # found in the Lost Cave ...
    live.set_flag(0x094, False)
    live.set_flag(0x095, True)                                               # ... and not home yet
    live.set_var(0x4084, 1)                                                  # the Resort Gorgeous scene that walks her there
    live.set_var(0x4036, 0)
    live.set_var(0x403B, 0)
    live.warp_to((3, 54), 39, 12)
    live.set_dex(3)                                                          # she asks only for what has been seen: #1-3, one of them in the party
    live.set_var(0x4036, 150)                                                # first she wants something nobody has: the script walks the request away
    out = ""
    for _ in range(6):
        out = _call(live, "quest", name="selphy")
        if "present" in out:
            break
    assert "present" in out, out
    assert not live.r.read_flag(0x095)
    assert ra.states(live.r, live.c.ltm)[541983] == "yes"
    assert "already brought" in _call(live, "quest", name="selphy")


def test_selphy_at_home_is_visited_without_a_second_rescue(live):
    """The state every later call starts from: she has walked home, which hides her resort sprite (0x094) again."""
    live.load("post_hof")
    live.set_flag(0x093)
    live.set_flag(0x094)
    live.set_flag(0x095, False)
    live.set_var(0x4084, 2)
    live.set_var(0x4036, 0)
    live.set_var(0x403B, 0)
    live.warp_to((3, 54), 39, 12)
    live.set_dex(3)
    out = ""
    for _ in range(6):
        out = _call(live, "quest", name="selphy")
        if "present" in out:
            break
    assert "present" in out, out


def test_a_long_wait_for_selphy_is_not_cut_off_by_the_watchdog(live):
    live.load("post_hof")
    live.set_flag(0x093)
    live.set_flag(0x094)
    live.set_flag(0x095, False)
    live.set_var(0x4084, 2)
    live.set_var(0x4036, 0)
    live.set_var(0x403B, 0)
    live.warp_to((3, 54), 39, 12)
    live.set_dex(0)
    live.set_dex(1, seen=1)                                                  # she can only ask for Bulbasaur, which is not in the party
    out = _call(live, "quest", name="selphy")
    assert "call quest('selphy') again" in out and "no progress" not in out, out


def test_the_photo_printer_puts_the_party_on_the_trainer_card(live):
    live.load("post_hof")
    live.set_var(0x4043, 0)
    live.set_money(1000)
    live.warp_to((10, 14), 16, 14)
    before = live.r.read_money()
    out = _call(live, "quest", name="trainer_card")
    assert "Printed" in out and live.r.read_money() == before - 50, out
    assert ra.states(live.r, live.c.ltm)[541986] == "yes"
    assert "already printed" in _call(live, "quest", name="trainer_card")
    assert live.r.detect_context() == GameContext.OVERWORLD


def _sevii(live) -> None:
    """A post-story team in Pallet Town with all seven islands open and no trainer left to stop it."""
    post_story_team(live)
    live.set_var(0x4076, 6)
    live.set_var(0x4071, 4)
    live.set_var(0x407E, 3)
    live.set_var(0x407B, 5)
    for item in (367, 368):                                                  # Tri-Pass, Rainbow Pass
        live.give_key_item(item)
    for flag in (0x079, 0x07E, 0x091, 0x089, 0x08E, 0x2E3, 0x2D6, 0x2DC, 0x844):
        live.set_flag(flag)
    live.defeat_all_trainers()
    live.warp_to((3, 0), 6, 8)


def _travel(live, destination: str, calls: int = 8) -> str:
    out = ""
    for _ in range(calls):
        live.repel()
        live.heal_hp()
        out = _call(live, "go_to", destination=destination)
        if live.r.detect_context() == GameContext.IN_BATTLE:
            live.c._execute("flee_battle", "{}")
            continue
        if "call go_to" not in out.lower() and "Interrupted" not in out:
            break
    return out


@pytest.mark.parametrize("destination,expected", [("Kindle Road", (3, 45)), ("Pattern Bush", (1, 121)), ("Sevault Canyon", (3, 64)), ("Selphy's House", (39, 0))])
def test_go_to_reaches_a_named_place_on_the_sevii_islands(live, destination, expected):
    _sevii(live)
    out = _travel(live, destination)
    assert tuple(live.r.read_current_map()) == expected, out


def test_walking_into_the_lost_cave_room_rescues_selphy_as_the_quest_says(live):
    """quest('selphy') sends an unrescued run to go_to('Lost Cave Room 10'): that really does start the scene, the battle and her way out."""
    _sevii(live)
    live.set_flag(0x093, False)                                              # she is still in the cave ...
    live.set_flag(0x094)                                                     # ... and not at the resort
    live.set_var(0x4083, 0)
    live.set_var(0x4084, 0)
    live.set_flag(0x500 + 606, False)                                        # Lady Selphy has not been fought
    assert "Lost Cave Room 10" in _call(live, "quest", name="selphy")
    for _ in range(8):
        live.repel()
        live.heal_hp()
        _call(live, "go_to", destination="Lost Cave Room 10")
        if live.r.detect_context() == GameContext.IN_BATTLE:
            assert sweep_stage.win_battle(live)
        live.c._execute("advance_dialog", "{}")
        if not live.r.read_flag(0x095):
            break
    assert live.r.read_flag(0x093) and not live.r.read_flag(0x095), (live.r.read_current_map(), live.r.read_player_pos())     # found, and walked home
    live.c._execute("close_menus", "{}")
    assert "still lost" not in _call(live, "quest", name="selphy")


def test_picking_up_berry_forests_berries_earns_its_achievement(live):
    _sevii(live)
    live.set_flag(2231, False)                                               # the forest not yet visited
    for flag in range(1090, 1103):
        live.set_flag(flag)                                                  # every patch picked ...
    for flag in (1090, 1091):
        live.set_flag(flag, False)                                           # ... but two
    assert ra.states(live.r, live.c.ltm)[541972] == "no"
    live.c.run_mode = "completionist"
    _travel(live, "Berry Forest")
    for _ in range(4):
        live.repel()
        _call(live, "pick_up_items")
        if live.r.detect_context() == GameContext.IN_BATTLE:
            live.c._execute("flee_battle", "{}")
    assert ra.states(live.r, live.c.ltm)[541972] == "yes"
