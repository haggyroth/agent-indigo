"""Two Pokémon of one species in the party: the one on the field is told apart by its personality value, not by "the first of that species"."""
from types import SimpleNamespace

from game.memory_reader import active_slot
from game.state import PokemonStatus
from knowledge.battle import xp_share_hint
from knowledge.matchup import Foe, better_matchup, low_hp_advice, roster, switch_options


def mon(slot, species=25, pid=0, level=20, hp=50, name="PIKACHU"):
    return PokemonStatus(slot=slot, level=level, current_hp=hp, max_hp=50, status="healthy", species_id=species, species_name=name,
                         move_names=["Thunder Shock"], pp=[30, 0, 0, 0], personality=pid)


def reader(species, pid=0):
    return SimpleNamespace(read_active_battle_species=lambda: species, read_active_battle_personality=lambda: pid)


TWINS = [mon(0, pid=111), mon(1, pid=222), mon(2, species=16, pid=333, name="PIDGEY")]


def test_the_personality_value_decides_between_twins():
    assert active_slot(reader(25, 111), TWINS) == 0
    assert active_slot(reader(25, 222), TWINS) == 1
    assert active_slot(reader(25, 999), TWINS) == 0           # no match (a transformed battler…): the first of the species, as before


def test_one_of_a_species_never_needs_the_personality_value():
    no_pid = SimpleNamespace(read_active_battle_species=lambda: 16)
    assert active_slot(no_pid, TWINS) == 2
    assert active_slot(reader(150), TWINS) is None
    assert active_slot(reader(0), [mon(0, species=0)]) is None      # nothing on the field yet


def test_the_roster_marks_one_active_and_offers_the_twin():
    line = roster(TWINS, 25, foe_name="EKANS", foe_level=11, active_i=1)
    assert line.count("ACTIVE") == 1, line
    assert switch_options(TWINS, 25, 1).lower().count("pikachu") == 1


def test_the_low_hp_advice_is_about_the_twin_that_is_fighting():
    party = [mon(0, pid=111, hp=50), mon(1, pid=222, hp=4)]
    foe = Foe(name="EKANS", level=20, hp=40, max_hp=40, moves=("Wrap",))
    assert "4/50" in low_hp_advice(party, 25, foe, active_i=1)
    assert low_hp_advice(party, 25, foe, active_i=0) == ""
    assert better_matchup(party, 25, foe=foe, active_i=0) == ""


def test_the_xp_hint_does_not_take_the_benched_ace_for_the_twin_on_the_field():
    party = [mon(0, pid=111, level=12), mon(1, pid=222, level=18)]
    assert "keep it fighting" in xp_share_hint(party, 25, 12, grind_target=20, active_i=1)
    assert "switch_pokemon" in xp_share_hint(party, 25, 12, grind_target=20, active_i=0)
