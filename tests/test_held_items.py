"""Held items, battle boosters and Repel strategy (pure)."""
from types import SimpleNamespace as P

from game.constants import SPECIES_NAMES
from knowledge.bag import booster_note
from knowledge.held_items import describe, holder_for, holding_line, suggest
from knowledge.repel import note as repel_note

ID = {v: k for k, v in SPECIES_NAMES.items()}
LEFTOVERS, EXP_SHARE, MYSTIC_WATER, EVERSTONE, LIGHT_BALL = 200, 182, 209, 195, 202


def mon(name, level, moves=("Tackle",), held=0):
    return P(species_id=ID[name], species_name=name, nickname="", level=level, move_names=list(moves), max_hp=40, current_hp=40,
             held_item=held)


def test_effects_are_described_from_the_decomp_data():
    assert "1/16" in describe(LEFTOVERS) and "+10% to Water" in describe(MYSTIC_WATER) and "Exp." in describe(EXP_SHARE)


def test_holders_follow_the_item():
    party = [mon("Squirtle", 30, ["Water Gun", "Tackle"]), mon("Pidgey", 12, ["Gust"]), mon("Pikachu", 20, ["Thunder Shock"])]
    assert holder_for(MYSTIC_WATER, party).species_name == "Squirtle"        # the one that attacks with Water
    assert holder_for(EXP_SHARE, party).species_name == "Pidgey"             # the one that lags
    assert holder_for(LEFTOVERS, party).species_name == "Squirtle"           # the ace
    assert holder_for(LIGHT_BALL, party).species_name == "Pikachu"
    assert holder_for(EVERSTONE, party) is None                              # never suggested: it stops evolution


def test_suggestions_skip_items_already_held_and_name_the_call():
    party = [mon("Squirtle", 30, ["Water Gun"]), mon("Pidgey", 12, ["Gust"])]
    lines = suggest(party, [(EXP_SHARE, 1), (EVERSTONE, 1), (13, 5)])
    assert len(lines) == 1 and "give_item('Exp. Share', 'Pidgey')" in lines[0]
    party[1].held_item = EXP_SHARE
    assert suggest(party, [(EXP_SHARE, 1)]) == [] and holding_line(party) == "Holding: Pidgey — Exp. Share"


def test_boosters_are_listed_with_when_to_spend_them():
    assert booster_note([(13, 3)], True) == ""
    t = booster_note([(75, 2), (74, 1)], True)
    assert "X Attack ×2" in t and "Dire Hit" in t and "Gym Leader" in t
    assert "not worth it against a wild" in booster_note([(75, 1)], False)


def test_repel_only_when_the_route_is_beneath_the_lead():
    route2 = (3, 20)                                                         # wild L2-5
    assert "Repel" in repel_note(route2, 20, 0, 2, 5)
    assert repel_note(route2, 4, 0, 2, 5) == ""                              # lead too weak: a Repel would not work
    assert repel_note(route2, 20, 0, 0, 5) == "" and repel_note(route2, 20, 0, 2, 2) == ""    # no Repel / still building a team
    assert repel_note(route2, 20, 0, 2, 5, wanted_here=True) == ""
    assert "40 steps left" in repel_note(route2, 20, 40, 0, 5)


AMULET_COIN, KINGS_ROCK, QUICK_CLAW, SITRUS, LUM, FIGY = 189, 187, 183, 142, 141, 143


def fighter(name, level, speed, held=0):
    p = mon(name, level, held=held)
    p.stats = (100, 80, 80, speed, 80, 80)
    return p


def test_amulet_coin_goes_to_the_lead_because_it_only_pays_if_the_holder_is_sent_out():
    party = [mon("Pidgey", 12, ["Gust"]), mon("Squirtle", 30, ["Water Gun"])]
    assert holder_for(AMULET_COIN, party).species_name == "Pidgey"
    assert "sent out" in describe(AMULET_COIN)


def test_quick_claw_suits_a_slow_fighter_and_kings_rock_a_fast_one():
    party = [fighter("Raichu", 50, 140), fighter("Golem", 48, 55), fighter("Pidgeot", 47, 120), fighter("Caterpie", 5, 10)]
    assert holder_for(QUICK_CLAW, party).species_name == "Golem"              # not Caterpie: only the main fighters
    assert holder_for(KINGS_ROCK, party).species_name == "Raichu"


def test_a_second_item_goes_to_the_next_empty_handed_pokemon():
    party = [fighter("Raichu", 50, 140, held=LEFTOVERS), fighter("Golem", 48, 55), fighter("Pidgeot", 47, 120)]
    lines = suggest(party, [(SITRUS, 2)])
    assert lines == ["Sitrus Berry: give_item('Sitrus Berry', 'Golem') — eaten once, by itself, to heal the holder when its HP drops below half"]


def test_one_item_per_pokemon_and_berries_come_last():
    party = [fighter("Raichu", 50, 140), fighter("Golem", 48, 55)]
    lines = suggest(party, [(LUM, 1), (LEFTOVERS, 1)])
    assert [l.split(":")[0] for l in lines] == ["Leftovers", "Lum Berry"]
    assert "'Raichu'" in lines[0] and "'Golem'" in lines[1]


def test_confusing_berries_are_never_suggested():
    assert suggest([fighter("Raichu", 50, 140)], [(FIGY, 5)]) == []


def test_every_effect_the_advice_names_exists_in_the_game_data():
    from knowledge import held_items as h
    from knowledge.held_items_data import HELD_ITEMS
    real = {eff for _n, eff, _p in HELD_ITEMS.values()}
    named = h._ACE | h._LAGGING | h._LEAD | h._BERRY_WORTH | set(h._PLAIN) | set(h._PRIORITY) | set(h._ONLY)
    assert named - real == set()
