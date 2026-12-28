"""The route guide names the step the run is really at, and its places come from the map data."""
import copy
import re
from types import SimpleNamespace as NS

import pytest

from knowledge import navigation as nav
from knowledge.map_graph_data import MAP_KIND, MAP_WARPS
from memory.long_term import DEFAULTS, LongTermMemory

BASE = ["starter_chosen", "delivered_oaks_parcel"]
LATE = [*BASE, "got_cut", "got_silph_scope", "got_poke_flute", "got_surf"]


PAST = [*BASE, "got_cut", "reached_lavender"]


def at(map_id, badges):
    return NS(map_bank=map_id[0], map_id=map_id[1], badges=badges)


def test_missing_cut_never_reads_as_being_stuck():
    text = nav.get_route_guidance(at(nav.VERMILION, 3), BASE)
    assert "stuck" not in text and "ship has left" not in text and "quest('cut')" in text


@pytest.mark.parametrize("badges,milestones,wanted,passed", [
    (0, ["starter_chosen"], "Oak's Parcel", "Brock"),
    (4, [*BASE, "got_cut"], "Rocket Hideout", "Silph Co."),                  # indoors the last entry for the badge count was quoted: Silph Co., three steps early
    (4, [*BASE, "got_cut", "got_silph_scope"], "Pokemon Tower", "Silph Co."),
    (4, LATE[:-1], "Koga", "Silph Co."),
    (5, LATE, "Saffron City", "Safari"),                                    # ... and Surf again, to a run that has it
])
def test_indoors_and_out_the_objective_is_the_phases_own(badges, milestones, wanted, passed):
    for here in ((10, 12), (3, 50)):                                         # a Pokémon Center; an outdoor map with no entry of its own
        lines = nav.get_route_guidance(at(here, badges), milestones).splitlines()
        objective = next(line for line in lines if "bjective:" in line)
        assert wanted in objective and passed not in objective, objective


def test_every_phase_has_a_step_and_every_guide_entry_a_real_phase():
    assert {p for d in nav.ROUTE_GUIDE.values() for p in d} <= set(nav.STORY_PATH) and set(nav._LOCAL_BEARING) <= set(nav.STORY_PATH)
    seen = {nav.derive_phase(at((3, 0), b), m) for b in range(9) for m in ([], BASE[:1], BASE, LATE[:3], [*LATE[:3], "reached_lavender"], LATE[:4], LATE[:5], LATE)}
    assert seen == set(nav.STORY_PATH)


def test_a_fifth_badge_that_is_not_kogas_still_leads_to_koga():
    assert nav.derive_phase(at((3, 0), 5), [*LATE, "beat_sabrina"]) == "post_flute_heading_south"
    assert nav.derive_phase(at((3, 0), 5), [*LATE, "beat_koga"]) == "post_surf_to_saffron_or_cinnabar"
    assert nav.derive_phase(at((3, 0), 6), [*LATE, "beat_koga", "beat_blaine"]) == "post_surf_to_saffron_or_cinnabar"


@pytest.mark.parametrize("town,quarter", [(nav.VIRIDIAN, "north-east"), (nav.CELADON, "south-west"), (nav.FUCHSIA, "south-west"), (nav.SAFFRON, "north-east"), (nav.CINNABAR, "north-east")])
def test_gyms_are_in_the_quarter_their_door_is_in(town, quarter):
    x, y = next((x, y) for x, y, dest in MAP_WARPS[town] if MAP_KIND.get(dest) == "gym")
    assert nav._door(town, "gym") == f"{quarter}, door at ({x},{y})"
    assert any(f"{quarter}, door at ({x},{y})" in text for text in nav.ROUTE_GUIDE[town].values())


def test_no_place_is_given_a_hand_written_corner():
    texts = [t for d in nav.ROUTE_GUIDE.values() for t in d.values()] + [x for o, h, _d in nav.STORY_PATH.values() for x in (o, h)] + list(nav.BUILDING_DETAIL.values())
    for text in texts:
        assert not re.search(r"\b(NE|NW|SE|SW)\b|(north|south)-(west|east)(?!, (door )?at \(| of )", text), text


def test_the_bearing_fits_the_map_and_there_is_none_indoors():
    assert nav.get_travel_direction(at(nav.VIRIDIAN, 8), LATE) == "W"        # Route 22 is west of Viridian
    assert nav.get_travel_direction(at((3, 42), 8), LATE) == "N"
    assert nav.get_travel_direction(at(nav.VERMILION, 3), LATE) == "N" and nav.get_travel_direction(at((3, 26), 3), PAST) == "W"
    assert nav.get_travel_direction(at((5, 4), 1), BASE) is None


def test_the_journal_records_what_the_cartridge_proves(tmp_path):
    ltm = LongTermMemory.__new__(LongTermMemory)
    ltm.data, ltm.save = copy.deepcopy(DEFAULTS), lambda: None
    live = {("party", 1), ("flag", 0x829), ("flag", 0x237), ("badge", 0)}
    assert ltm.adopt_proven_milestones(lambda s: s in live) == ["starter_chosen", "delivered_oaks_parcel", "got_cut"]      # the badge is the main loop's
    assert ltm.adopt_proven_milestones(lambda s: s in live) == []
    assert nav.derive_phase(at(nav.VERMILION, 3), ltm.data["milestones"]) == "post_surge_heading_east"
    assert ltm.reconcile_model_milestones(lambda s: s != ("flag", 0x237) and s in live) == ["got_cut"]                     # an older save, loaded later


@pytest.mark.parametrize("here", [nav.LAVENDER, nav.CELADON, nav.SAFFRON, (3, 26), (3, 25), (10, 12), nav.CERULEAN])
def test_past_rock_tunnel_the_goal_is_erika_and_not_the_tunnel(here):
    text = nav.get_route_guidance(at(here, 3), PAST)
    assert "Rock Tunnel" not in text and "Reach Lavender" not in text and ("Celadon" in text or "Erika" in text), text


def test_before_lavender_the_tunnel_is_still_the_way():
    assert "Rock Tunnel" in nav.get_route_guidance(at(nav.CERULEAN, 3), PAST[:-1])


def test_the_visited_flags_prove_that_the_tunnel_is_behind():
    ltm = LongTermMemory.__new__(LongTermMemory)
    ltm.data, ltm.save = copy.deepcopy(DEFAULTS), lambda: None
    assert "reached_lavender" in ltm.adopt_proven_milestones(lambda s: s == ("flag", 0x894))
