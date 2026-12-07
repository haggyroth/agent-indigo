"""Route 20 is two sealed seas: the sweep and go_to aim at the half the target is in (watched run 2026-12-07: from Cinnabar the sweep landed in the west corridor and every
trainer in the east sea — x 54-111 — was "no walkable path"). No emulator."""
from types import SimpleNamespace as NS

import pytest

from knowledge.flight import best_flight
from knowledge.map_graph import node_for, route_to

CINNABAR, FUCHSIA, ROUTE20, ROUTE19 = (3, 8), (3, 7), (3, 38), (3, 37)


def test_the_map_graph_splits_route_20_and_the_east_sea_is_reached_from_route_19():
    assert node_for(*ROUTE20, 0, 16) == (3, 38, "W") and node_for(*ROUTE20, 111, 9) == (3, 38, "E")
    from_fuchsia = route_to(FUCHSIA, (3, 38, "E"))
    assert from_fuchsia and [s[2][:2] for s in from_fuchsia][-2:] == [ROUTE19, ROUTE20]
    # from Cinnabar the east sea is a long way round (out of the west corridor, back across Kanto)
    assert len(route_to(CINNABAR, (3, 38, "E")) or []) > len(from_fuchsia) + 5


def test_best_flight_measures_each_towns_walk_to_the_region():
    towns = [CINNABAR, FUCHSIA]
    by_map = best_flight(500, ROUTE20, towns)                      # map-level: Cinnabar (the west corridor is next to it) wins
    assert by_map[0] == CINNABAR
    east = {CINNABAR: 400.0, FUCHSIA: 40.0}
    assert best_flight(500, ROUTE20, towns, rest=lambda t: east[t])[0] == FUCHSIA


pytest.importorskip("openai")
from agent.lm_studio_client import AgentClient   # noqa: E402


def test_go_to_resolves_a_region_destination():
    c = AgentClient.__new__(AgentClient)
    goal, name = c._resolve_destination("map:3,38,E")
    assert goal == (3, 38, "E") and "Route 20" in name
    assert c._resolve_destination("map:3,38")[0] == (3, 38)       # the plain form is unchanged
    assert c._resolve_destination("map:12,0")[0] == (12, 0)


def test_a_sweep_target_names_its_half():
    c = AgentClient.__new__(AgentClient)
    assert c._target_region(ROUTE20, 111, 9) == "E" and c._target_region(ROUTE20, 5, 16) == "W"
    assert c._target_region((3, 0), 5, 5) is None                  # an ordinary map has no halves
    assert c._target_region((1, 3), 35, 5) is None                 # a cave's pocket (Mt. Moon B2F) is entered from inside, not by aiming go_to at it
    c.reader = NS(read_current_map=lambda: ROUTE20, read_player_pos=lambda: (0, 16))
    assert c._region_steps(ROUTE20, 111, 9) >= 8                   # round by Fuchsia: far enough for go_to to take it, not the pocket walker
    assert c._region_steps(ROUTE20, 5, 16) == 0                    # same half
