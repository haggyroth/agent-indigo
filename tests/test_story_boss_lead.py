"""The story bosses (the Silph Co. rival, Giovanni) are met by the best matchup, never the XP-share laggard (pure; no emulator)."""
from types import SimpleNamespace as NS

from game.constants import SPECIES_NAMES
from knowledge.party import story_boss_lead, travel_lead
from knowledge.story_bosses import BOSS_TEAMS, boss_team

IDS = {n: i for i, n in SPECIES_NAMES.items()}


def mon(species, level, moves, hp=90):
    return NS(species_id=IDS[species], species_name=species, level=level, current_hp=hp, max_hp=hp, move_names=moves, pp=[10] * len(moves))


def silph_party():
    """The watched run's team: an L26 Beedrill was `travel_lead`, the L33 Graveler has Rock Throw."""
    return [mon("Raticate", 31, ["Hyper Fang"]), mon("Pidgeotto", 34, ["Wing Attack"]), mon("Beedrill", 26, ["Twineedle", "Cut"]),
            mon("Raichu", 29, ["Thunder Shock"]), mon("Ivysaur", 27, ["Giga Drain"]), mon("Graveler", 33, ["Rock Throw", "Magnitude"])]


def test_travel_lead_would_have_put_the_laggard_in_front_of_the_rival():
    assert silph_party()[travel_lead(silph_party())].species_name == "Beedrill"


def test_the_rival_is_met_by_a_matchup_not_the_laggard():
    party = silph_party()
    lead = party[story_boss_lead(party, "rival_silph", "bulbasaur")]      # Bulbasaur → the rival carries Charmander → Charizard, Pidgeot, Gyarados
    assert lead.species_name in ("Graveler", "Raichu")                    # Rock / Electric hit Charizard, Pidgeot and Gyarados for double or more — never the L26 Beedrill
    assert lead.level >= 29


def test_a_laggard_far_below_the_top_never_leads_a_boss_even_with_a_good_type():
    party = [mon("Pidgeotto", 40, ["Wing Attack"]), mon("Graveler", 20, ["Rock Throw"])]
    assert story_boss_lead(party, "rival_silph", "bulbasaur") == 0


def test_a_hurt_or_fainted_mon_never_leads_and_nobody_able_is_none():
    party = [mon("Graveler", 33, ["Rock Throw"], hp=0), mon("Pidgeotto", 34, ["Wing Attack"])]
    assert story_boss_lead(party, "rival_silph", "bulbasaur") == 1
    assert story_boss_lead([party[0]], "rival_silph", "bulbasaur") is None


def test_an_unplaced_starter_blends_every_rival_party_and_an_unknown_boss_falls_back_to_the_strongest():
    assert {n for n, _l in boss_team("rival_silph", "")} >= {"Charizard", "Blastoise", "Venusaur"}
    party = silph_party()
    assert party[story_boss_lead(party, "nobody", "")].species_name == "Pidgeotto"      # boss_lead: the highest level
    assert set(BOSS_TEAMS) == {"rival_silph", "giovanni_hideout", "giovanni_silph"}
