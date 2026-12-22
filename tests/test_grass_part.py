"""A route's grass that can only be walked to from another part of the same map is still this route's grass."""
from types import SimpleNamespace as NS

import pytest

from game.state import GameContext

ROUTE_5 = (3, 23)
LANE, STRIP = (31, 32), (27, 0)          # out of the Underground Path on the side lane; the top of the fenced grass
GRASS = [(27, 5), (26, 10)]


def client(at=LANE, strip_arrives=True):
    pytest.importorskip("openai")
    from agent.lm_studio_client import AgentClient
    from knowledge.map_regions import REGION_GRIDS
    c = AgentClient.__new__(AgentClient)
    here = {"pos": at}
    c.trips = []
    c.reader = NS(read_current_map=lambda: ROUTE_5, read_player_pos=lambda: here["pos"], detect_context=lambda: GameContext.OVERWORLD)
    c.tilemap = NS(refresh=lambda: None, grass_tiles=lambda: list(GRASS))
    c._sealed_grass, c._failed_grass, c._gate_why = set(), {}, ""
    c._npc_tiles = lambda: set()
    c._gate_ok = lambda req: True
    rows = REGION_GRIDS[ROUTE_5]

    def reachable(seeds=None):           # the grass hangs below part 1 (hops down into it); neither the lane nor the part under it can climb up
        tags = {rows[y][x] for x, y in (seeds or [here["pos"]])}
        return set(GRASS) | {STRIP} if "1" in tags else {LANE}
    c._reachable_tiles = reachable

    def go_to(destination, **kw):
        c.trips.append(destination)
        if strip_arrives:
            here["pos"] = STRIP
            return "Arrived at Route 5 (1 part)."
        return "Stopped at Cerulean City en route to Route 5 (1 part) after the 40-hop budget."
    c._go_to = go_to
    return c


def test_it_goes_round_to_the_part_the_grass_is_entered_from():
    c = client()
    assert c._reach_grass_part() and c.trips == ["map:3,23,1"]
    assert c._nearest_grass() == (27, 5) and ROUTE_5 not in c._sealed_grass


def test_nothing_to_do_where_the_grass_is_already_in_reach():
    c = client(at=STRIP)
    assert not c._reach_grass_part() and not c.trips


def test_a_way_round_that_does_not_arrive_is_not_retried_for_ever():
    c = client(strip_arrives=False)
    assert not c._reach_grass_part() and c._failed_grass[ROUTE_5] == 1
    assert not c._reach_grass_part() and not c._reach_grass_part()
    assert c._failed_grass[ROUTE_5] == 2 and len(c.trips) == 6          # two attempts of three calls each, then left alone
