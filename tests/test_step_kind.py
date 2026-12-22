"""The Tiles / Suggested / Travel hints follow the game's own step rule (collision bits, one-sided edges, ledges, elevation), not "elevation 3 is floor"."""
from game.tilemap_reader import TilemapReader

F, W, WATER, STAIR, HIGH, ANY, LEDGE, VOID, FAKE = 0x3000, 0x0400, 0x1000, 0x0000, 0x4000, 0xF000, 0x0401, 0x03FF, 0x3400
SYM = {".": F, "#": W, "~": WATER, "s": STAIR, "H": HIGH, "u": ANY, "v": LEDGE, "x": VOID, "f": FAKE}       # f: elevation 3 with a collision bit


def tiles(rows, live=True):
    """`rows` with a one-tile border round the map when `live` (the game's padded copy, where a connected neighbour shows)."""
    t = TilemapReader.__new__(TilemapReader)
    t._map_ptr, t._live_ptr = 1, 1 if live else None
    pad = 1 if live else 0
    t._height, t._width = len(rows) - 2 * pad, len(rows[0]) - 2 * pad
    t._entry = lambda x, y: SYM[rows[y + pad][x + pad]]
    t.metatile_behavior = lambda x, y: 0x3B if 0 <= x < t._width and 0 <= y < t._height and t._entry(x, y) == LEDGE else 0
    return t


def test_raised_ground_is_floor_from_above_and_a_wall_from_below():
    t = tiles([".HHs."], live=False)
    assert t.step_kind(1, 0, "E") == "floor"              # along the ridge: both hints said "wall", and "Travel E blocked"
    assert t.step_kind(0, 0, "E") == "wall"               # from the ground there is no way up here
    assert t.step_kind(2, 0, "E") == t.step_kind(3, 0, "W") == t.step_kind(4, 0, "W") == "floor"      # the stairs join the two
    assert t.passable_directions(1, 0) == {"N": False, "S": False, "W": False, "E": True}


def test_collision_bits_are_walls_whatever_the_elevation():
    assert tiles([".f"], live=False).step_kind(0, 0, "E") == "wall"


def test_water_needs_surf_and_is_open_to_a_surfer():
    t = tiles([".~~."], live=False)
    assert t.step_kind(0, 0, "E") == "water" and not t.passable_directions(0, 0)["E"]
    assert t.step_kind(1, 0, "E") == "floor" and t.step_kind(2, 0, "E") == "floor"       # on along the water, and ashore


def test_a_ledge_is_a_hop_one_way_only():
    t = tiles([".", "v", "."], live=False)
    assert t.step_kind(0, 0, "S") == "ledge" and t.passable_directions(0, 0)["S"]
    assert t.step_kind(0, 2, "N") == "wall"


def test_the_map_edge_is_open_where_another_map_is_connected():
    t = tiles(["x.x",
               "x.x",
               "xxx"])
    assert t.step_kind(0, 0, "N") == "map edge" and t.passable_directions(0, 0)["N"]
    assert t.step_kind(0, 0, "S") == t.step_kind(0, 0, "W") == "oob"
    assert tiles(["."], live=False).step_kind(0, 0, "N") == "oob"
    assert t.surroundings_str(0, 0) == "N:map edge S:oob W:oob E:oob"


def test_a_one_sided_edge_is_a_wall_from_that_side():
    t = tiles([".."], live=False)
    t.metatile_behavior = lambda x, y: 0x30 if (x, y) == (0, 0) else 0                  # MB_IMPASSABLE_EAST
    assert t.step_kind(0, 0, "E") == t.step_kind(1, 0, "W") == "wall"
