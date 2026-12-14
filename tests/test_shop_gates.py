"""Picking a Mart passes over one behind a story gate (Saffron without the Tea)."""
from types import SimpleNamespace

from agent.skills.nav import NavMixin
from knowledge.navigation import nearest_mart

ROUTE_7 = (3, 25, "0")


def _skills(closed):
    nav = NavMixin.__new__(NavMixin)
    nav._closed_by_gate = lambda target: "gate guards want Tea" if tuple(target) in closed else ""
    return nav


def test_the_nearest_mart_is_passed_over_when_it_is_behind_a_gate():
    first = nearest_mart(ROUTE_7)[0]
    assert _skills(set())._nearest_open_mart(ROUTE_7)[0] == first
    other = _skills({first})._nearest_open_mart(ROUTE_7)[0]
    assert other != first and other == nearest_mart(ROUTE_7, exclude=[first])[0]


def test_with_every_mart_gated_the_nearest_is_returned_so_go_to_can_say_why():
    nav = NavMixin.__new__(NavMixin)
    nav._closed_by_gate = lambda target: "gated"
    assert nav._nearest_open_mart(ROUTE_7)[0] == nearest_mart(ROUTE_7)[0]


def test_a_town_the_party_can_fly_to_opens_a_mart_the_road_does_not():
    nav = NavMixin.__new__(NavMixin)
    nav.reader = SimpleNamespace(read_current_map=lambda: (13, 0), read_player_pos=lambda: (7, 8))            # the Indigo Plateau's Pokémon Center
    road_shut = lambda node, target, route, avoid: (route, None if tuple(node[:2]) == (3, 10) else "Victory Road's boulders need Strength")
    nav._respect_gates = road_shut
    nav._fly_towns = lambda: {}
    assert "Strength" in nav._closed_by_gate((14, 5))
    nav._fly_towns = lambda: {(3, 10): "saffron city"}
    assert nav._closed_by_gate((14, 5)) == ""
