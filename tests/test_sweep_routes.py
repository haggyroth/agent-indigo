"""The dungeon planners behind quest('sweep …') (agent/skills/sweep_routes.py) over the real decomp grids: every item ball and trainer must have a way to it."""
from knowledge import mansion_route, silph_route, vr_route
from knowledge.area_sweeps import AREAS


def _open_targets(area):
    d = AREAS[area]
    return [(tuple(m), x, y) for _f, m, x, y in (*d["trainer_pos"], *d["item_pos"])]


def test_every_silph_target_has_a_route_once_the_bosses_are_gone():
    for floor, x, y in _open_targets("Silph Co."):
        stands = {t for t, _b in silph_route.beside((x, y))}
        plan = silph_route.plan(silph_route.SILPH_1F, (8, 20), frozenset(), silph_route.reach({floor: stands}), True)
        assert plan is not None, (floor, x, y)


def test_every_mansion_target_has_a_route_from_the_front_door():
    for floor, x, y in _open_targets("Pokémon Mansion"):
        for switch in (0, 1):
            plan = mansion_route.plan((1, 59), (8, 32), switch, goal=lambda fl, a, b: fl == floor and abs(a - x) + abs(b - y) == 1)
            assert plan is not None, (floor, x, y, switch)


def test_the_mansion_room_a_hole_drops_into_has_no_way_back_up():
    """Why the router walks out and comes in again: from the landing at 1F (19,24) nothing upstairs is reachable."""
    assert mansion_route.plan((1, 59), (19, 24), 0, goal=lambda fl, a, b: fl == (1, 60)) is None
    assert mansion_route.plan((1, 59), (8, 32), 0, goal=lambda fl, a, b: fl == (1, 60)) is not None


def _stands(floor, x, y):
    f = vr_route.floor(floor)
    return {t for t in ((x, y + 1), (x, y - 1), (x + 1, y), (x - 1, y)) if 0 <= t[0] < f.w and 0 <= t[1] < f.h and f.step_ok(t, (x, y))}


def test_victory_road_pushes_toward_a_ball_off_the_main_path():
    """1F's ball at (14,1) sits behind boulders the walk through the cave never needs to move."""
    boulders = vr_route.initial_boulders(vr_route.VR_1F)
    assert vr_route.walkable(vr_route.VR_1F, (11, 19), boulders, (), _stands(vr_route.VR_1F, 14, 1)) is None
    act = vr_route.plan_to(vr_route.VR_1F, (11, 19), boulders, (), vr_route.VR_1F, _stands(vr_route.VR_1F, 14, 1))
    assert act is not None and act[0] == "push"


def test_walkable_finds_an_open_target_without_a_search():
    boulders = vr_route.initial_boulders(vr_route.VR_2F)
    assert vr_route.walkable(vr_route.VR_2F, (1, 9), boulders, (), [(1, 9)]) == (1, 9)


def test_no_way_answers_are_remembered():
    goals = {(0, 0)}                                  # a wall: nothing can stand there
    args = (vr_route.VR_1F, (11, 19), vr_route.initial_boulders(vr_route.VR_1F), (), vr_route.VR_1F, goals)
    assert vr_route.plan_to(*args) is None
    assert ((vr_route.VR_1F, ((0, 0),)), vr_route.VR_1F, ((vr_route.VR_1F, ()), (vr_route.VR_2F, ()), (vr_route.VR_3F, ()))) in vr_route._NO_WAY
    assert vr_route.plan_to(*args) is None


# ── the walker's rocks, and the ferry between islands (they need the agent stack) ────────────────────
from types import SimpleNamespace as NS          # noqa: E402

import pytest                                    # noqa: E402


def _client():
    pytest.importorskip("openai")
    from agent.lm_studio_client import AgentClient
    return AgentClient.__new__(AgentClient)


def test_only_the_rocks_a_push_stands_on_or_pushes_over_are_in_the_way():
    c = _client()
    rocks = {(36, 15), (34, 14), (2, 2)}
    up = [("push", (36, 15), "Up")]                                # Mt. Ember: the stand itself is a rock
    left = [("push", (36, 14), "Left")]                            # ... and the boulder's landing tile is another
    assert c._rocks_in_the_way(up, rocks) == {(36, 15)} and c._rocks_in_the_way(left, rocks) == {(34, 14)}
    assert c._rocks_in_the_way([("goto", (38, 11))], rocks) == set()


def test_the_ember_route_is_only_for_the_ledge_ball():
    c = _client()
    ball, other = ("item", 1, (1, 97), 38, 10), ("item", 2, (1, 97), 13, 6)
    c.reader = NS(read_current_map=lambda: (1, 97), read_player_pos=lambda: (38, 16))
    assert c._route_ember([other], other, "call") is None
    assert c._route_ember([ball], ball, "call") is None            # already on the ledge: the ordinary pick-up


def test_vermilion_is_on_the_mainland_side_of_the_water():
    """Island 0 is the pier's name in the ferry's menus, not an island: a target on Vermilion City's map must not ask for a ferry from the mainland."""
    from knowledge.ferry import side_of
    assert side_of((3, 5)) == side_of((3, 3)) == 0
    assert side_of((3, 13)) == 2 and side_of((1, 109)) == 3 and side_of((3, 45)) == 1


def test_a_ladders_landing_tile_is_not_a_place_for_a_walk_to_stop():
    """Victory Road 2F (34,19): in the warp list, never warped from. walk_to "stepped through" it and came straight back, for ever."""
    c = _client()
    c.tilemap = NS(refresh=lambda: None, read_warps=lambda: [(34, 19), (34, 9)], is_real_warp=lambda x, y: (x, y) == (34, 9))
    assert c._landing_only((34, 19)) and not c._landing_only((34, 9)) and not c._landing_only((34, 18))
