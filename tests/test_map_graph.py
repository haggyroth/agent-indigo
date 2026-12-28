from knowledge.map_graph import (
    MAP_CONNECTIONS, MAP_WARPS, MAP_KIND, bfs_route, route_to, nearest_of_kind,
    node_for,
)


def test_graph_has_early_overworld():
    # Pallet Town connects north to Route 1, south to Route 21.
    assert MAP_CONNECTIONS[(3, 0)]["North"] == (3, 19)
    assert MAP_CONNECTIONS[(3, 0)]["South"] == (3, 39)
    # Route 1 north to Viridian City.
    assert MAP_CONNECTIONS[(3, 19)]["North"] == (3, 1)


def test_already_there_is_empty():
    assert bfs_route((3, 0), (3, 0)) == []


def test_multi_hop_pallet_to_viridian_is_clean_norths():
    # The un-gated early stretch is still a simple connection walk.
    route = route_to((3, 0), (3, 1))         # Pallet → Viridian City
    assert [d for _, d, _m in route] == ["North", "North"]   # Route 1 → Viridian
    assert route[-1][2] == (3, 1)


def test_pallet_to_pewter_uses_a_warp_across_the_split_route2():
    # Route 2 is split into disconnected regions (#59); the walk must WARP across (a gate
    # building or Viridian Forest), never "cross the North edge" from the sealed south half.
    route = route_to((3, 0), (3, 2))
    assert route is not None
    assert route[-1][:2] == ("connection", "North")      # ends entering Pewter
    assert route[-1][2][:2] == (3, 2)
    assert any(step[0] == "warp" for step in route), "must cross Route 2 via a warp"


def test_route2_south_needs_a_warp_but_north_is_direct():
    south = route_to(node_for(3, 20, 5, 60), (3, 2))
    assert south[0][0] == "warp"                         # not the sealed north edge
    assert south[-1][:2] == ("connection", "North")
    north = route_to(node_for(3, 20, 5, 14), (3, 2))
    assert [s[:2] for s in north] == [("connection", "North")]


def test_node_for_regionizes_split_map():
    south, north = node_for(3, 20, 5, 60), node_for(3, 20, 5, 14)
    assert south[:2] == north[:2] == (3, 20) and south != north and len(south) == 3
    assert node_for(3, 1) == (3, 1)                    # non-split map unchanged
    assert node_for(3, 1, 10, 10) == (3, 1)


def test_route4_west_to_cerulean_routes_through_mt_moon():
    # Route 4 is one map split by Mt. Moon: you arrive from Route 3 on the WEST side and
    # Cerulean's seam is on the EAST side — reachable only THROUGH the cave.
    route = route_to(node_for(3, 22, 19, 6), (3, 3))   # west side of Route 4
    assert route is not None
    assert route[-1][:2] == ("connection", "East") and route[-1][2][:2] == (3, 3)
    maps = [step[2][:2] for step in route]
    assert (1, 1) in maps, "route must pass through Mt. Moon 1F"
    assert route[0][:2] == ("warp", (19, 5))           # first hop = the cave entrance warp


def test_route4_east_to_cerulean_is_direct_seam():
    east = node_for(3, 22, 32, 5)                      # B1F exit / Cerulean side
    route = route_to(east, (3, 3))
    assert [s[:2] for s in route] == [("connection", "East")]


def test_node_for_regionizes_route4_by_position():
    assert node_for(3, 22, 19, 6) != node_for(3, 22, 32, 5)


def test_connection_only_route_to_pewter_is_not_the_naive_four_norths():
    # Regression for #59: the direct (3,20)->North->Pewter walk is a lie from the
    # south region. bfs_route (connection-only) must NOT offer it as a 4-step walk.
    route = bfs_route((3, 0), (3, 2))
    naive = route is not None and [d for d, _ in route] == ["North"] * 4
    assert not naive, "connection-only routing must not claim a straight walk to Pewter"


def test_unreachable_returns_none():
    # A map id with no connection route from Pallet (isolated / indoor-only).
    assert bfs_route((3, 0), (99, 99)) is None


def test_warps_and_kinds_present():
    # Rival's house (4,2) has three door warps back to Pallet Town (3,0).
    assert (4, 2) in MAP_WARPS
    assert all(dest == (3, 0) for _, _, dest in MAP_WARPS[(4, 2)])
    # There are Pokémon Centers / gyms / marts classified for waypoints.
    kinds = set(MAP_KIND.values())
    assert {"pokecenter", "mart", "gym"} <= kinds


def test_route_to_uses_warp_into_building():
    # Viridian City → its gym is a single warp step.
    route = route_to((3, 1), (5, 1))  # (5,1) = Viridian Gym
    assert route is not None
    assert route[-1][2] == (5, 1)
    assert any(step[0] == "warp" for step in route)


def test_nearest_of_kind_finds_pokecenter():
    got = nearest_of_kind((3, 1), "pokecenter")  # from Viridian City
    assert got is not None
    target, steps = got
    assert MAP_KIND.get(target) == "pokecenter"
    assert steps and steps[-1][2] == target


def test_door_centers_collapses_doormat():
    from game.pathfinding import door_centers
    # 3-tile doormat -> the middle (functional) tile
    assert door_centers([(4, 8), (5, 8), (3, 8)]) == [(4, 8)]
    # single door unchanged; separate doors kept
    assert door_centers([(4, 8)]) == [(4, 8)]
    assert sorted(door_centers([(3, 8), (4, 8), (5, 8), (10, 2)])) == [(4, 8), (10, 2)]


def test_the_indigo_plateaus_center_counts_as_a_mart_from_the_plateau():
    """Chain run: shop() from the Indigo Plateau walked back for Viridian's Mart; the Plateau's Center has a clerk of its own."""
    from knowledge.navigation import nearest_mart
    from knowledge.map_graph import nearest_of_kind
    assert nearest_mart((3, 9))[0] == (13, 0)                       # the Plateau: its own Center sells
    assert nearest_mart((3, 4)) == nearest_of_kind((3, 4), "mart")   # Pallet-side Viridian-area start: an ordinary Mart still wins


def test_nearest_center_skips_one_a_trip_could_not_reach_and_finds_the_next_across_the_water():
    """Route 23 (south of Victory Road): the graph's nearest Center is the Indigo Plateau's via the North edge, which is not walkable from there; the next one is Viridian's,
    reached across Route 23's Surf gap."""
    from knowledge.map_graph import nearest_of_kind, node_for
    cur = node_for(3, 42, 10, 72)
    first = nearest_of_kind(cur, "pokecenter")
    assert first[0] == (13, 0)
    second = nearest_of_kind(cur, "pokecenter", exclude=[first[0]])
    assert second[0] == (5, 4) and any(s[0] == "surf" for s in second[1])
    assert nearest_of_kind(cur, "pokecenter", exclude=[(13, 0), (5, 4)])[0] not in {(13, 0), (5, 4)}
    assert nearest_of_kind((3, 4), "pokecenter") == nearest_of_kind((3, 4), "pokecenter", exclude=[])   # no exclusion: unchanged


def test_from_open_water_on_route_23_the_route_goes_by_the_shores_not_the_phantom_south_edge():
    """Surfing mid-lake on Route 23 (9,97) has no region of its own, so a plain-map start only saw the map's plain-keyed South connection — whose bottom row is solid wall. go_to
    said 'No walkable opening on the South edge' for 5,000 calls; the way to Route 22 is the gatehouse warp on the south shore, and to the Plateau Victory Road."""
    from knowledge.map_graph import node_for, route_to, nearest_of_kind
    here = node_for(3, 42, 9, 97)
    assert here == (3, 42)                                           # a water tile: no region
    to_22 = route_to(here, (3, 41))
    assert to_22[0][:2] == ("warp", (8, 153)) and not any(s[0] == "connection" and s[1] == "South" and s[2] == (3, 41) for s in to_22)
    to_plateau = route_to(here, (3, 9))
    assert to_plateau[0][2][:2] == (1, 39)                           # in through Victory Road's door, not straight up the (unwalkable) North edge
    assert nearest_of_kind(here, "pokecenter")[0] == (5, 4)          # Viridian's, round by the gatehouse


def test_mom_counts_as_a_healer_from_route_21_but_a_center_is_still_cinnabar():
    """From Route 21 the Center is Cinnabar's; Mom's house in Pallet (once the rival is beaten) is a heal spot too — and the nearer of the two from the north end."""
    from knowledge.map_graph import HEAL_KINDS, MAP_KIND, nearest_of_kind, node_for
    assert MAP_KIND[(4, 0)] == "home"
    start = node_for(3, 39, 10, 10)                      # Route 21 (the north half, next to Pallet)
    assert nearest_of_kind(start, "pokecenter")[0] != (4, 0)
    assert nearest_of_kind(start, HEAL_KINDS)[0] == (4, 0)
    assert nearest_of_kind((4, 0), HEAL_KINDS) == ((4, 0), [])


def test_the_pokemon_mansion_is_grind_ground_for_a_mid_level_trainee_in_cinnabar():
    from knowledge.grind_routes import best_grass
    from knowledge.map_graph import CAVE_GRIND_MAPS, GRASS_MAPS
    assert CAVE_GRIND_MAPS <= GRASS_MAPS
    goal, _ = best_grass((3, 8), 29)                      # a L29 trainee standing in Cinnabar
    assert goal in CAVE_GRIND_MAPS, goal


def test_mt_ember_exterior_routes_the_south_arrival_over_the_boulder_puzzle_to_the_summit_path():
    """#435: the south arrival and the Summit Path door are joined only by clearing both Strength boulders — a hop to the far side, then the cave's floors, then the summit."""
    route = route_to((1, 97, "2"), (1, 101), coarse=False)
    assert route and route[0] == ("cut", (16, 46), (1, 97, "1"))
    assert [step[1] for step in route if step[0] == "warp"][0] == (14, 24)
    assert route[-1] == ("warp", (29, 7), (1, 101))


def test_a_pocket_behind_a_smashed_rock_belongs_to_the_side_the_rock_was_on():
    # Cerulean Cave 2F: (9,14) is only reachable by smashing the rock at (9,13). With no region there, routing took every ladder of the floor to be in reach and never moved.
    node = node_for(1, 73, 9, 14)
    assert node == node_for(1, 73, 9, 12) and len(node) == 3
    assert route_to(node, (1, 72))[0][:2] == ("warp", (7, 14))           # the only ladder of that part, not the nearer-looking (13,4)


def _gen_regions():
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("gen_regions", Path(__file__).resolve().parents[1] / "tools" / "gen_regions.py")
    gen = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gen)
    return gen


def test_a_path_through_untagged_ground_joins_the_two_ends_it_runs_between():
    paths = _gen_regions().pocket_paths
    tree = {(4, 5, 1, 8, 3, 8)}
    assert paths(tree, {(5, 2, 63, 5)}, {4: "3", 2: "1"}) == ([], [(4, 2, 63, 5)])                       # past the tree, over a ledge: one way only
    assert paths(set(), {(1, 5, 9, 9), (5, 2, 63, 5)}, {1: "0", 2: "1"}) == ([(1, 2)], [])                # ledges alone need no HM
    assert paths(tree, set(), {4: "3", 5: "1"}) == ([], [])                                                # a direct link is BLOCKER_LINKS' business


def test_lavender_and_cerulean_are_joined_by_route_9_without_saffron():
    """Without Fly every way back west was planned through Saffron, so it was refused for want of the Tea; the road over Route 9 was open all the time."""
    saffron = {(3, 10)}
    for start, end in ((node_for(3, 4, 10, 10), (3, 3)), (node_for(3, 3, 22, 20), (3, 4))):
        way = route_to(start, end, avoid_maps=saffron, coarse=False)
        assert way and any(kind == "cut" and to[:2] == (3, 27) for kind, _arg, to in way), way


def test_pocket_tags_follow_rocks_to_one_region_only():
    gen = _gen_regions()

    def tags(row: str) -> dict:
        """One-row map: letters are floor (a region per run), '*' a rock, '#' a wall. Upper-case runs have a ladder."""
        lab, label, soft, known = [-1] * len(row), -1, [], {}
        for x, ch in enumerate(row):
            if ch == "*":
                soft.append((x, 0))
            elif ch != "#":
                if x == 0 or row[x - 1] != ch:
                    label += 1
                lab[x] = label
                if ch.isupper():
                    known[label] = ch
        return gen.pocket_tags([lab], len(row), 1, soft, known)

    assert tags("A*b") == {1: "A"}
    assert tags("A**b") == {1: "A"}             # rocks side by side
    assert tags("A*b*c") == {1: "A", 2: "A"}    # a pocket behind a pocket
    assert tags("A*b*C") == {}                  # which side is open depends on the rock that was smashed
    assert tags("A#b") == {}                    # a wall is not a rock
