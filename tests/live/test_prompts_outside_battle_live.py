"""Questions and counters outside a battle, as the third set of 20-step sample runs (2026-12-27) met them: a new move after a Rare Candy, the coin clerk, and the lifts."""
import json

import pytest

from game.constants import Addr
from game.state import GameContext
from knowledge.growth import exp_for_level
from knowledge.growth_data import GROWTH_RATE

WING_ATTACK, FLAMETHROWER = 17, 53
RARE_CANDY, TEA = 68, 369
HIDEOUT_LIFT, FLAG_POSTER, FLAG_LIFT, LIFT_KEY, FLAG_B1F_GRUNT = (1, 46), 0x26D, 0x2A5, 356, 0x500 + 362


def _call(live, name, **args):
    return str(live.c._execute(name, json.dumps(args)))


def _candy_for(live, species, level, moves):
    """Give a freshly staged Pokémon a Rare Candy. Returns (the tool's answer, the Pokémon afterwards)."""
    live.load("threemon")
    live.give_item(RARE_CANDY, 2)
    slot = 0
    live.patch_mon(slot, species=species, level=level, exp=exp_for_level(GROWTH_RATE[species], level), moves=list(moves), pps=[10] * 4)
    out = _call(live, "use_item", item="Rare Candy", target=str(slot + 1))
    assert live.r.detect_context() == GameContext.OVERWORLD, out
    assert dict(live.r.read_items_pocket()).get(RARE_CANDY) == 1
    x, y = live.r.read_player_pos()
    live.m.hold("Down", 16)
    live.m.hold("Up", 16)
    live.m.tick(20)
    assert live.r.detect_context() == GameContext.OVERWORLD                    # really free: a key press opens nothing
    return out, live.r.read_party()[slot]


def test_a_rare_candy_answers_the_question_about_a_new_move(live):
    """Venusaur learns Growth at L41 with four better moves: "Stop trying to teach Growth?" stayed open, the tool said it was done, and nothing could be called."""
    moves = (70, 75, 202, 22)                                                  # Strength, Razor Leaf, Giga Drain, Vine Whip
    out, mon = _candy_for(live, 3, 40, moves)
    assert mon.level == 41 and tuple(mon.move_ids) == moves, out
    assert "L40→L41" in out and "Growth" in out, out


def test_a_rare_candy_puts_a_better_move_over_the_weakest(live):
    out, mon = _candy_for(live, 6, 33, (10, 45, 52, 163))                      # Scratch, Growl, Ember, Slash; Charizard learns Flamethrower at L34
    assert FLAMETHROWER in mon.move_ids and 45 not in mon.move_ids and {10, 52, 163} <= set(mon.move_ids), (out, mon.move_names)
    assert "learned Flamethrower (forgot Growl)" in out, out


def test_a_move_offered_by_an_evolution_goes_over_the_weakest_too(live):
    """Charmeleon → Charizard at L36 offers Wing Attack: A pressed through the evolution said YES and forgot the first move, whatever it was."""
    out, mon = _candy_for(live, 5, 35, (163, 53, 45, 52))                      # Slash, Flamethrower, Growl, Ember
    assert mon.species_id == 6 and mon.level == 36, out
    assert WING_ATTACK in mon.move_ids and {163, 53, 52} <= set(mon.move_ids), (out, mon.move_names)


def test_an_evolution_keeps_four_better_moves(live):
    moves = (53, 89, 126, 70)                                                  # Flamethrower, Earthquake, Fire Blast, Strength
    out, mon = _candy_for(live, 5, 35, moves)
    assert mon.species_id == 6 and tuple(mon.move_ids) == moves, (out, mon.move_names)
    assert "offered Wing Attack and kept its moves" in out, out


@pytest.mark.parametrize("text_speed", [0, 1, 2])                              # slow, mid (where it went wrong), fast
def test_the_coin_clerk_sells_what_was_asked_for(live, text_speed):
    """100 coins were asked for, 200 bought and "bought 0 so far" reported: the clerk's list opened between two presses of the check for it, so A bought from it unseen."""
    from knowledge.game_corner_data import COIN_CASE, GAME_CORNER
    live.load("celadon_gym_door")
    live.give_key_item(COIN_CASE[0])
    live.set_flag(COIN_CASE[1])
    live.set_coins(0)
    live.set_money(9000)
    assert live.c._go_to_map_tuple(GAME_CORNER, "Celadon Game Corner", "x") is None
    options = live.m.read32(0x0300500C) + 0x14                                 # gSaveBlock2: the text speed is its low three bits
    live.m.write8(options, (live.m.read8(options) & ~7) | text_speed)
    out = _call(live, "game_corner", action="buy_coins", amount=100)
    assert (live.r.read_coins(), live.r.read_money()) == (100, 7000), out
    assert out.startswith("Bought 100 coins for ¥2000. Coins: 100"), out
    assert live.r.detect_context() == GameContext.OVERWORLD


def test_the_coin_clerk_sells_a_big_and_a_small_lot(live):
    from knowledge.game_corner_data import COIN_CASE
    live.load("celadon_gym_door")
    live.give_key_item(COIN_CASE[0])
    live.set_flag(COIN_CASE[1])
    live.set_coins(10)
    live.set_money(20000)
    out = _call(live, "game_corner", action="buy_coins", amount=550)
    assert (live.r.read_coins(), live.r.read_money()) == (560, 9000), out


def _in_the_hideout_lift(live, grunt_beaten):
    live.load("post_surge")
    live.defeat_all_trainers()
    for flag, on in ((FLAG_B1F_GRUNT, grunt_beaten), (FLAG_POSTER, True), (FLAG_LIFT, True)):
        live.set_flag(flag, on)
    live.give_key_item(LIFT_KEY)
    live.warp_to((1, 45), 20, 24)
    live.c._walk_into_elevator("x")
    assert tuple(live.r.read_current_map()) == HIDEOUT_LIFT


@pytest.mark.parametrize("grunt_beaten", [False, True])
def test_heal_works_from_inside_the_hideout_lift(live, grunt_beaten):
    """It said "No pokemon center reachable from here", and go_to refused to leave until the team was healed."""
    _in_the_hideout_lift(live, grunt_beaten)
    live.m.write16(Addr.PARTY_DATA + 0x56, 5)                                  # the lead's HP
    out = _call(live, "heal")
    assert out.startswith("Healed the party"), out


# (the lift's map, the floor to enter it from, its door there)
LIFTS = {"Celadon Department Store": ((10, 6), (10, 2), (6, 1)), "Silph Co.": ((1, 58), (1, 47), (22, 3))}


@pytest.mark.parametrize("building", LIFTS)
def test_heal_and_go_to_work_from_inside_the_other_lifts(live, building):
    lift, floor, door = LIFTS[building]
    live.load("post_surge")
    live.give_key_item(TEA)                                                    # Saffron's guards
    live.defeat_all_trainers()
    live.warp_to(floor, door[0], door[1] + 2)
    live.c._walk_to(*door)
    assert tuple(live.r.read_current_map()) == lift
    live.m.write16(Addr.PARTY_DATA + 0x56, 5)
    out = _call(live, "heal")
    assert out.startswith("Healed the party"), out
