"""knowledge.cave_route: which ladder (or hole in the ice) comes next in Cerulean Cave and Icefall Cave (pure; floors generated from the decomp)."""
from knowledge import cave_route as cr
from knowledge.area_sweeps import AREAS
from knowledge.map_graph import node_for, route_to

CERULEAN_1F, ICEFALL_ENTRANCE, ICEFALL_1F = (1, 72), (1, 110), (1, 111)
FOUR_ISLAND = (3, 15)


def test_every_item_in_both_caves_has_a_way_from_the_front_door():
    for area, floor, pos in (("Cerulean Cave", CERULEAN_1F, (33, 20)), ("Four Island / Icefall Cave", ICEFALL_ENTRANCE, (17, 29))):
        for _flag, mp, x, y in AREAS[area]["item_pos"]:
            if mp != FOUR_ISLAND:
                assert cr.leg(floor, pos, mp, (x, y)) is not None, (area, mp, x, y)


def test_a_target_on_the_same_stretch_of_floor_needs_no_ladder():
    assert cr.leg(CERULEAN_1F, (33, 20), CERULEAN_1F, (25, 5)) == ()


def test_cracked_ice_becomes_a_way_down_and_heals_after_the_floor_is_left():
    cracked = {(ICEFALL_1F, (8, 9)), (ICEFALL_1F, (9, 9))}
    assert cr.leg(ICEFALL_1F, (11, 8), ICEFALL_1F, (7, 3)) == ()                       # fresh ice: walk across
    how, floor, _stand, _button = cr.leg(ICEFALL_1F, (11, 8), ICEFALL_1F, (7, 3), cracked)
    assert (how, floor) == ("drop", ICEFALL_1F)                                       # cracked: down, round and back up, where the ice is whole again


def test_the_way_out_is_the_door_on_the_entrance_floor():
    assert cr.way_out("Icefall Cave") == (17, 30) and cr.way_out("Cerulean Cave") == (33, 21)


def test_green_paths_western_water_routes_to_outcast_island_and_round_by_the_bush_eastwards():
    west_sea = node_for(3, 59, 11, 2)
    assert west_sea == (3, 59, "1")
    assert route_to(west_sea, (3, 58))[0][0] == "connection"
    assert route_to(west_sea, (3, 60))[0][:2] == ("warp", (45, 10))                   # into the Pattern Bush: the rocks seal the sea
