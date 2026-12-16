"""Vitamins and Rare Candy (pure): who should get what, and when a vitamin would do nothing."""
from types import SimpleNamespace as P

from knowledge.bag import vitamin_block, vitamin_notes, vitamin_target

HP_UP, PROTEIN, IRON, CARBOS, CALCIUM, RARE_CANDY, ZINC = 63, 64, 65, 66, 67, 68, 70


def mon(name, level, moves, atk=100, spa=100, evs=(0,) * 6):
    return P(species_name=name, nickname="", level=level, move_names=list(moves), max_hp=150, current_hp=150,
             evs=tuple(evs), stats=(150, atk, 90, 90, spa, 90))


def team():
    return [mon("Machamp", 55, ["Cross Chop", "Strength"], atk=180, spa=80),
            mon("Raichu", 54, ["Thunderbolt", "Thunder Wave", "Surf"], atk=110, spa=150),
            mon("Pidgeot", 52, ["Fly", "Wing Attack"], atk=120, spa=90),
            mon("Caterpie", 4, ["Tackle"])]


def test_protein_goes_to_the_physical_attacker_and_calcium_to_the_special_one():
    assert vitamin_target(team(), PROTEIN).species_name == "Machamp"
    assert vitamin_target(team(), CALCIUM).species_name == "Raichu"


def test_the_other_vitamins_go_to_a_main_fighter():
    for iid in (HP_UP, IRON, CARBOS, ZINC):
        assert vitamin_target(team(), iid).species_name == "Machamp"


def test_a_capped_stat_passes_the_vitamin_to_the_next_fighter():
    party = team()
    party[0].evs = (0, 100, 0, 0, 0, 0)
    assert vitamin_target(party, PROTEIN).species_name == "Pidgeot"
    assert "can't take any more Protein" in vitamin_block(party[0], PROTEIN)


def test_the_total_cap_blocks_every_vitamin():
    m = mon("Machamp", 55, ["Strength"], evs=(255, 95, 80, 80, 0, 0))
    assert "510" in vitamin_block(m, ZINC)


def test_an_attack_vitamin_is_not_suggested_when_nobody_attacks_that_way():
    party = [mon("Machamp", 55, ["Cross Chop"])]
    assert vitamin_target(party, CALCIUM) is None and vitamin_notes(party, [(CALCIUM, 3)]) == []


def test_notes_name_the_call():
    lines = vitamin_notes(team(), [(PROTEIN, 2), (RARE_CANDY, 1), (13, 5)])
    assert lines == ["Protein ×2: use_item('Protein', target='Machamp') — permanently raises Attack; it attacks with physical moves",
                     "Rare Candy: use_item('Rare Candy', target='Machamp') — +1 level, worth most on a high-level fighter (those levels are the slowest to earn)"]


def test_unreadable_evs_never_block():
    m = mon("Machamp", 55, ["Strength"], evs=())
    assert vitamin_block(m, PROTEIN) == ""
