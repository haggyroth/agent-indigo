"""The second sample check of 2026-12-28 against the real game: a two-on-two battle, a Pokémon blown away by Whirlwind, Route 20's last trainer, and the reasons two gyms did not give."""
import json

import pytest

from game.constants import SPECIES_NAMES, Addr
from game.state import GameContext

MON, SIZE = Addr.BATTLE_MON0_SPECIES, 0x58
TWINS = 0x500 + 484                                                         # Twins Eli & Anne on Route 8: Clefairy and Jigglypuff, side by side


def _call(live, tool, **args):
    return str(live.c._execute(tool, json.dumps(args)))


def _hp(live, b, hp, most=None):
    live.m.write16(MON + SIZE * b + 0x28, hp)
    if most:
        live.m.write16(MON + SIZE * b + 0x2C, most)


def _team(live):
    """Venusaur, Pidgeotto and Sandshrew."""
    live.load("post_surge")
    live.patch_mon(0, moves=[33, 15, 0, 0], pps=[35, 30, 0, 0], species=3, level=36)                       # Tackle, Cut
    while len(live.r.read_party()) < 3:
        live.add_mon(27, 30, moves=(33, 16, 0, 0), pps=(35, 35, 0, 0))
    live.patch_mon(1, species=17, moves=[33, 16, 0, 0], pps=[35, 35, 0, 0], level=30)                      # Tackle, Gust
    live.heal_hp()


def _foe_knows(live, b, move):
    for i in range(4):
        live.m.write16(MON + SIZE * b + 0x0C + 2 * i, 0 if i else move)
        live.m.write8(MON + SIZE * b + 0x24 + i, 0 if i else 30)


def _twins(live):
    """In front of the Twins, up to the first choice; theirs only know Pound (no Sing: a sleeper would use no move)."""
    _team(live)
    live.defeat_all_trainers()
    live.set_flag(TWINS, False)
    live.warp_to((3, 26), 40, 6)
    out = ""
    for _ in range(6):
        out = _call(live, "quest", name="sweep Routes 6-8, Saffron, Vermilion", auto_trainers=False)
        if live.r.detect_context() == GameContext.IN_BATTLE:
            if live.r.is_double_battle():
                break
            _call(live, "flee_battle")
    assert live.r.is_double_battle(), out
    _call(live, "advance_dialog")
    assert live.r.our_battler() == 0 and live.r.battler_choosing(0)
    _foe_knows(live, 1, 1), _foe_knows(live, 3, 1)


def _line(live):
    from agent.observation import _two_on_two
    from game.memory_reader import sides
    return _two_on_two(live.r, *sides(live.r))[0]


def test_each_of_the_two_gets_its_own_choice(live):
    _twins(live)
    _hp(live, 1, 200, 200), _hp(live, 3, 200, 200)
    assert "choose for Venusaur" in _line(live)
    pp = [live.r.read_active_battle_moves(b)[2] for b in (0, 2)]
    out = _call(live, "use_move", move="Tackle")
    assert "Tackle is chosen for Venusaur" in out and "now choose for Pidgeotto" in out
    assert [live.r.read_active_battle_moves(b)[2] for b in (0, 2)] == pp                                  # nothing has been played yet
    assert "choose for Pidgeotto" in _line(live)
    out = _call(live, "use_move", move="Gust")
    assert "Used Gust with Pidgeotto" in out and "now choose for Venusaur" in out
    assert live.r.read_active_battle_moves(0)[2][0] < pp[0][0] and live.r.read_active_battle_moves(2)[2][1] < pp[1][1]      # each used the move it was given


def test_the_battle_goes_on_choice_by_choice_once_the_left_foe_is_down(live):
    """The runaway: with Clefairy down and Jigglypuff standing every answer read "foe fainted" and A was pressed for whole turns."""
    _twins(live)
    _hp(live, 1, 1), _hp(live, 3, 600, 600)
    _call(live, "use_move", move="Tackle")
    out = _call(live, "use_move", move="Tackle")
    assert "foe Clefairy fainted" in out and "foe Jigglypuff" in out
    assert live.r.foe_battler() == 3 and live.r.read_enemy_lead().species_name.lower() == "jigglypuff" and live.r.read_enemy_lead().current_hp > 0
    before = sum(live.r.read_active_battle_moves(0)[2])
    for _ in range(2):
        _call(live, "use_move", move="Tackle"), _call(live, "use_move", move="Tackle")
    assert before - sum(live.r.read_active_battle_moves(0)[2]) == 2                                        # two calls, two turns
    _hp(live, 3, 1)
    _call(live, "use_move", move="Tackle")
    assert "Battle is over" in _call(live, "use_move", move="Tackle") and live.r.detect_context() == GameContext.OVERWORLD


def test_the_partners_disabled_move_is_refused_and_not_pressed_for_ever(live):
    _twins(live)
    _hp(live, 1, 300, 300), _hp(live, 3, 300, 300)
    _call(live, "use_move", move="Tackle")
    base = Addr.DISABLE_STRUCTS + Addr.DISABLE_STRUCT_SIZE * 2
    live.m.write16(base + 4, 33), live.m.write8(base + 0xB, 0x44)                                          # Pidgeotto's Tackle
    assert "Tackle is DISABLED" in _call(live, "use_move", move="Tackle")
    assert "Used Gust with Pidgeotto" in _call(live, "use_move", move="Gust")


def test_a_switch_and_a_faint_in_a_two_on_two(live):
    _twins(live)
    _hp(live, 1, 300, 300), _hp(live, 3, 300, 300)
    assert "already on the field" in _call(live, "switch_pokemon", target="2")
    out = _call(live, "switch_pokemon", target="3")
    assert "is chosen for Venusaur" in out and "now choose for Pidgeotto" in out
    out = _call(live, "use_move", move="Gust")
    third = SPECIES_NAMES[live.r.read_active_battle_species(0)]
    assert third != "Venusaur" and f"now choose for {third}" in out
    _hp(live, 2, 1)                                                                                       # Pidgeotto falls to the next hit
    out = ""
    for _ in range(12):
        out = _call(live, "use_move", move=next(n for n, q in zip(*live.r.read_active_battle_usable_pp()[1:3]) if n and q))
        if "forcing a replacement" in out:
            break
        live.r.battler_hp(2) and live.r.read_active_battle_hp(2) > 1 and _hp(live, 2, 1)
        live.r.battler_hp(0) and _hp(live, 0, live.m.read16(MON + 0x2C))
    assert "forcing a replacement" in out and "Venusaur" in out.split("Healthy:")[1] and third not in out.split("Healthy:")[1], out
    out = _call(live, "switch_pokemon", target=str(next(i for i, p in enumerate(live.r.read_party()) if p.species_id == 3) + 1))
    assert "Switched in Venusaur" in out and live.r.read_active_battle_species(2) == 3


def test_an_item_is_one_of_the_two_choices(live):
    _twins(live)
    _hp(live, 1, 300, 300), _hp(live, 3, 300, 300)
    live.give_item(13, 3)                                                                                 # Potion
    slot = next(i for i, p in enumerate(live.r.read_party()) if p.species_id == 3)
    live.m.write16(Addr.PARTY_DATA + 100 * slot + 0x56, 40), _hp(live, 0, 40)
    pp = sum(live.r.read_active_battle_moves(0)[2])
    out = _call(live, "use_item", item="Potion")
    assert "now choose for Pidgeotto" in out, out
    out = _call(live, "use_move", move="Gust")
    assert "Used Gust with Pidgeotto" in out and "now choose for Venusaur" in out, out
    assert live.r.count_item(13) == 2 and sum(live.r.read_active_battle_moves(0)[2]) == pp                # the Potion was its turn: no move of its own


def test_transform_is_not_taken_for_somebody_else_coming_in(live):
    _team(live)
    live.patch_mon(1, moves=[144, 0, 0, 0], pps=[10, 0, 0, 0], species=132, level=40)                      # Ditto: the Pokémon that is out changes its species
    live.heal_hp()
    live.defeat_all_trainers()
    live.warp_to((3, 26), 40, 6)
    assert live.wild_battle()
    _call(live, "advance_dialog")
    _hp(live, 1, 300, 300)
    _foe_knows(live, 1, 33)
    _call(live, "switch_pokemon", target="2")
    out = _call(live, "use_move", move="Transform")
    assert "Used Transform" in out and "sent" not in out and live.r.read_active_battle_species() != 132, out


@pytest.mark.parametrize("move", [18, 46])                                    # Whirlwind, Roar
def test_a_pokemon_blown_away_has_not_fainted_and_nobody_elses_move_is_pressed(live, move):
    """The foe answers a switch by blowing the new one away: the next use_move looked its slot up in one Pokémon and pressed it in another, then said "Your lead fainted"."""
    _team(live)
    live.defeat_all_trainers()
    live.warp_to((3, 26), 40, 6)
    assert live.wild_battle()
    _call(live, "advance_dialog")
    live.m.write32(Addr.BATTLE_TYPE_FLAGS, live.m.read32(Addr.BATTLE_TYPE_FLAGS) | Addr.BATTLE_TYPE_TRAINER)      # in a wild battle Whirlwind ends it
    _hp(live, 1, 400, 400)
    _foe_knows(live, 1, move)
    live.m.write8(MON + SIZE + 0x2A, 100)                                      # its level against ours decides whether it works
    party = live.r.read_party()
    out = _call(live, "switch_pokemon", target=str(next(i for i, p in enumerate(party) if i and p.current_hp) + 1))
    assert "sent it straight back" in out and "fainted" not in out, out
    assert all(p.current_hp for p in live.r.read_party())
    was = SPECIES_NAMES[live.r.read_active_battle_species()]
    name = next(n for n, q in zip(*live.r.read_active_battle_usable_pp()[1:3]) if n and q)
    out = _call(live, "use_move", move=name)
    assert f"Used {name}" in out and f"sent {was} back" in out and "Nobody fainted" in out, out


def test_route_20s_last_trainer_is_reached_from_cinnabars_side(live):
    live.load("post_hof")                                                     # (before that, Bill's scene starts on Cinnabar)
    live.warp_to((3, 8), 14, 4)
    live.set_badges(0xFF)
    live.patch_mon(0, moves=[57, 19, 0, 0], pps=[15, 15, 0, 0])                                            # Surf, Fly
    live.defeat_all_trainers()
    live.set_flag(1753, False)                                                                               # (73,16), on the sandbar
    out = ""
    for _ in range(12):
        live.repel()
        out = _call(live, "quest", name="sweep Routes 19-21", auto_trainers=False)
        if live.r.detect_context() == GameContext.IN_BATTLE:
            if live.m.read32(Addr.BATTLE_TYPE_FLAGS) & Addr.BATTLE_TYPE_TRAINER:
                break
            _call(live, "flee_battle")
    assert live.r.detect_context() == GameContext.IN_BATTLE and tuple(live.r.read_current_map()) == (3, 38), out
    assert 66 <= live.r.read_player_pos()[0] <= 80


def test_saffron_gym_names_the_pads_to_take_and_what_a_pad_did(live):
    live.load("blaine_won")
    live.defeat_all_trainers()
    live.warp_to((14, 3), 14, 21)
    from knowledge.gym_pads import SABRINA_PADS
    seen = []
    for _ in range(8):
        out = _call(live, "walk_to", x=14, y=12)
        if tuple(live.r.read_player_pos()) == (14, 12):
            break
        assert "joined only by teleport pads" in out, out
        x, y = (int(n) for n in out.split("take the pad")[1].split("(")[1].split(")")[0].split(","))
        out = _call(live, "walk_to", x=x, y=y)
        assert f"it took you to {SABRINA_PADS[(x, y)]}".replace(" ", "") in out.replace(" ", ""), out
        seen.append((x, y))
    assert seen and tuple(live.r.read_player_pos()) == (14, 12)                                           # following the answers leads to Sabrina


def test_viridian_gyms_buried_item_says_who_stands_on_it(live):
    live.load("blaine_won")
    live.defeat_all_trainers()
    live.warp_to((5, 1), 2, 4)
    live.give_key_item(261)                                                                               # the Itemfinder
    why = live.c._with_why("couldn't reach the item at (2,2)", (2, 2), underfoot=True)
    assert "Giovanni stands on (2,2)" in why and "challenge_leader()" in why
    assert "Giovanni stands on (2,2)" in _call(live, "walk_to", x=2, y=2)


def test_the_shop_takes_the_agents_own_names(live):
    live.load("post_surge")
    live.set_money(20000)
    live.warp_to((3, 6), 11, 15)
    live.repel()
    n = live.r.count_item(96)
    out = _call(live, "shop", item="Thunder Stone")
    assert live.r.count_item(96) == n + 1, out


def test_grind_trains_for_the_rematch_it_was_sent_away_for(live):
    live.load("post_surge")
    party = live.r.read_party()
    while len(party) < 3:
        live.add_mon(27, party[0].level, moves=(10, 28, 0, 0))
        party = live.r.read_party()
    for i in range(len(party)):
        live.patch_mon(i, level=30)
    levels = [p.level for p in live.r.read_party()]
    live.set_badges(0b101)                                                                                # Misty still to beat
    live.c.ltm.data["gym_losses"] = {"7/5": sum(levels)}
    live.warp_to((7, 5), 8, 9)
    live.defeat_all_trainers()
    refused = _call(live, "challenge_leader")
    goal = live.c._rematch_floor(live.r.read_party())
    assert "You blacked out in this gym" in refused and f"to L{goal}" in refused and goal > max(levels)
    out = _call(live, "grind", auto_battles=0)
    assert "Party is balanced" not in out, out
