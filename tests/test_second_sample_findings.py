"""The second 20-run sample check (2026-12-28), the parts that need no emulator: the rematch floor, the shop's names, Route 20's sandbar, the pads of Saffron Gym."""
from types import SimpleNamespace as NS

import pytest

from agent import obstacles
from agent.skills.nav import NavMixin
from knowledge.area_guide import facts_line
from knowledge.gym_pads import SABRINA_PADS, SAFFRON_GYM
from knowledge.map_graph import node_for, route_to
from knowledge.party import rematch_floor
from knowledge.shopping import ITEM_NAMES, item_label, resolve_item

FUCHSIA, CINNABAR, ROUTE_20 = (3, 7), (3, 8), (3, 38)
SANDBAR = node_for(3, 38, 72, 15)


@pytest.mark.parametrize("levels,need", [([24, 24, 24, 24, 25], 129), ([40, 12, 12], 72), ([30, 30, 30], 98), ([10], 18)])
def test_the_rematch_floor_is_the_lowest_that_brings_the_total(levels, need):
    floor = rematch_floor(levels, need)
    assert sum(max(floor, x) for x in levels) >= need > sum(max(floor - 1, x) for x in levels)


def test_no_rematch_floor_when_the_total_is_there():
    assert rematch_floor([30, 30], 60) == 0 and rematch_floor([], 8) == 0


def _nav(losses, bits=0b1):
    c = NavMixin.__new__(NavMixin)
    c.ltm = NS(data={"gym_losses": losses})
    c.reader = NS(read_badges=lambda: (bin(bits).count("1"), bits))
    return c


def test_grind_aims_at_what_the_lost_gym_asks_and_only_while_it_is_unbeaten():
    party = [NS(level=24), NS(level=24), NS(level=25)]
    assert _nav({"7/5": 73})._rematch_floor(party) == rematch_floor([24, 24, 25], 81) > 25
    assert _nav({"7/5": 73}, bits=0b11)._rematch_floor(party) == 0                    # Misty has been beaten since
    assert _nav({"7/5": 60})._rematch_floor(party) == 0 and _nav({})._rematch_floor(party) == 0
    assert _nav({"7/5": 60, "10/16": 73})._rematch_floor(party) == rematch_floor([24, 24, 25], 81)      # one of two lost gyms is met: the other one still counts


def test_every_sold_item_is_found_by_both_of_its_names():
    from knowledge.shop_stock import SHOPS
    for iid in {i for s in SHOPS for i in s[4]}:
        for name in {item_label(iid), ITEM_NAMES.get(iid, item_label(iid))}:
            assert resolve_item(name) == (iid, []), name
    assert resolve_item("thunder stone")[0] == resolve_item("ThunderStone")[0] == 96 and resolve_item("paralyze heal")[0] == 18
    assert resolve_item("x")[0] is None and resolve_item("")[0] is None


def test_the_sandbar_is_reached_from_cinnabar_and_left_that_way():
    assert [tuple(s[2][:2]) for s in route_to(CINNABAR, SANDBAR)] == [ROUTE_20, ROUTE_20]
    assert [tuple(s[2][:2]) for s in route_to(SANDBAR, CINNABAR)][-1] == CINNABAR
    there = route_to(node_for(3, 7, 25, 32), SANDBAR)
    assert there and (3, 8) in [tuple(s[2][:2]) for s in there]                       # from Fuchsia: round to Cinnabar, not into the east sea


def test_nothing_is_routed_through_the_cave_because_of_it():
    for a, b in ((node_for(3, 7, 25, 32), CINNABAR), (CINNABAR, FUCHSIA), (SANDBAR, FUCHSIA), (node_for(3, 7, 25, 32), SANDBAR)):
        assert not [s for s in route_to(a, b) if tuple(s[2][:2]) in {(1, m) for m in range(83, 88)}]


def test_the_observation_lists_every_pad_pair_of_saffron_gym_once():
    line = facts_line(SAFFRON_GYM)
    assert line.count("↔") == len(SABRINA_PADS) // 2 and "…" not in line and "→" not in line
    assert "(2,5)→(8,5)" in facts_line((2, 13))                                       # Lost Cave has one that goes one way only


def _survey(here, pos, grid, people=()):
    s = obstacles.Survey.__new__(obstacles.Survey)
    s.reader, s.tm, s.here, s.pos = NS(read_party=lambda: [], read_badges=lambda: (0, 0)), NS(), here, pos
    s.solid, s.people, s._floods, s._step = {"boulder": set(), "tree": set(), "rock": set()}, set(people), {}, None
    s._grids = {False: (grid, len(grid[0]), len(grid)), True: (grid, len(grid[0]), len(grid))}
    s.w, s.h = len(grid[0]), len(grid)
    return s


def test_a_room_behind_the_pads_names_the_pads():
    grid = [[False] * 32 for _ in range(26)]
    for x, y in ((20, 21), (20, 22), (28, 5), (28, 6), *SABRINA_PADS):
        grid[y][x] = True
    text = _survey(SAFFRON_GYM, (20, 21), grid).why((28, 6)).text
    assert "teleport pads" in text and "take the pad (20,20): walk_to" in text
    assert "no ground" in _survey((9, 9), (20, 21), grid).why((28, 6)).text            # any other map


def test_someone_on_the_tile_itself_is_not_in_the_way_of_it():
    grid = [[True] * 6 for _ in range(6)]
    assert "Giovanni stands on (2,2)" in _survey((5, 1), (2, 4), grid, {(2, 2)}).why((2, 2)).text
    assert "stands on (3,3) itself" in _survey((9, 9), (0, 0), grid, {(3, 3)}).why((3, 3)).text


def test_a_road_past_the_cut_tree_of_route_16_is_not_thrown_away_for_its_snorlax():
    """From Fly's house on Route 16, Snorlax asleep and no Tea: Route 6 is reached by Cut, Lavender, Rock Tunnel and Route 9 — it was "Saffron's guards want Tea"."""
    c = NavMixin.__new__(NavMixin)
    c._gate_ok = lambda req: "Tea" not in req.hint and "Snorlax" not in req.hint
    start, goal = node_for(25, 0, 4, 3), node_for(3, 24, 3, 16)
    route, why = c._respect_gates(start, goal, route_to(start, goal), set())
    assert why is None and [s for s in route if s[0] == "cut"] and not [s for s in route if s[0] == "snorlax"]
    c._gate_ok = lambda req: "Tea" not in req.hint and "Cut" not in req.hint and "Snorlax" not in req.hint
    assert c._respect_gates(start, goal, route_to(start, goal), set())[1]                 # no Cut either: still a reason, as before
