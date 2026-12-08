"""Victory Road, both ways: where a flight lands on the way to (or from) the cave, and what the cave costs on foot."""
from types import SimpleNamespace

import pytest

pytest.importorskip("openai")
from agent.lm_studio_client import AgentClient  # noqa: E402
from game.state import GameContext  # noqa: E402
from knowledge.flight import VR_FLOOR_TOLL, cave_toll  # noqa: E402
from knowledge.map_graph import route_to  # noqa: E402

PLATEAU, VIRIDIAN, PALLET, LAVENDER, ROUTE22, VR_1F = (3, 9), (3, 1), (3, 0), (3, 4), (3, 41), (1, 39)
TOWNS = {PALLET: "pallet", VIRIDIAN: "viridian", LAVENDER: "lavender", PLATEAU: "indigo plateau", (3, 2): "pewter", (3, 3): "cerulean"}


def test_the_toll_counts_the_floor_to_floor_steps_inside_the_cave():
    assert cave_toll(None) == 0 and cave_toll([]) == 0
    assert cave_toll(route_to((3, 41), VR_1F)) == 0                  # Route 22 -> Route 23 south -> 1F: into the cave, no floor crossed
    assert cave_toll(route_to(PALLET, (3, 3))) == 0                  # a trip that never goes near it
    over = cave_toll(route_to(PALLET, PLATEAU))                      # the whole way over: several floor warps
    assert over >= 3 * VR_FLOOR_TOLL
    assert cave_toll(route_to(PLATEAU, VR_1F)) >= 3 * VR_FLOOR_TOLL  # and 1F from the Plateau side is the cave backwards


def _client(here, pos=(10, 10), towns=TOWNS):
    c = AgentClient.__new__(AgentClient)
    c.flew = []
    c.reader = SimpleNamespace(detect_context=lambda: GameContext.OVERWORLD, read_current_map=lambda: here, read_player_pos=lambda: pos)
    c._fly_towns = lambda: dict(towns)
    c._fly_failed, c._avoid_maps = set(), ()
    c._fly_to = lambda key: (c.flew.append(key), "Flew to town.")[1]
    c._go_to = lambda *a, **k: ""
    return c


def test_a_trip_to_victory_road_1f_does_not_land_on_the_plateau_side():
    """The watched run: Lavender -> 'Victory Road' flew to the Indigo Plateau ("saves 328 tiles") and then tried to walk Route 23's north half to the cave's SOUTH door."""
    c = _client(LAVENDER)
    note = c._fly_ahead_inner("Victory Road")
    assert c.flew and c.flew[0] != "indigo plateau", (c.flew, note)


def test_the_way_south_from_the_plateau_flies_rather_than_crosses_the_cave():
    c = _client(PLATEAU, (11, 7))
    c._fly_ahead_inner("Route 22")
    assert c.flew and c.flew[0] != "indigo plateau"                 # off the Plateau: any town south of it beats the cave on foot


def test_a_trip_to_the_plateau_still_flies_to_a_town_south_of_the_cave_when_that_is_nearer():
    c = _client(LAVENDER)
    c._fly_ahead_inner("Indigo Plateau")
    assert c.flew and c.flew[0] in ("viridian", "pallet", "indigo plateau")      # flying straight to the Plateau (visited) is the best of all
