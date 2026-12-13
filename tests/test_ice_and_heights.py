"""Ice (Icefall Cave) and raised ground (Ruin Valley, Sevault Canyon) in the walker's maps: pure grids, no ROM."""
from game.pathfinding import find_path_spin, ice_slide
from game.tilemap_reader import TilemapReader

OPEN = lambda x, y: 0 <= x < 5 and 0 <= y < 1     # noqa: E731  (one row of five tiles)


def test_a_slide_runs_to_the_first_plain_tile():
    assert ice_slide((1, 0), "Right", OPEN, {(1, 0), (2, 0)}) == (3, 0)


def test_a_slide_stops_on_the_ice_when_the_next_tile_is_solid():
    assert ice_slide((1, 0), "Right", OPEN, {(1, 0), (2, 0), (3, 0), (4, 0)}) == (4, 0)


def test_a_tile_that_is_not_ice_stays_put():
    assert ice_slide((3, 0), "Right", OPEN, {(1, 0)}) == (3, 0)


def test_the_path_counts_a_slide_as_one_press():
    moves, stops = find_path_spin((0, 0), (4, 0), OPEN, 5, 1, {}, ice={(1, 0), (2, 0), (3, 0)})
    assert moves == ["Right"] and stops == [(4, 0)]


def test_a_tile_in_the_middle_of_the_ice_cannot_be_stopped_on():
    assert find_path_spin((0, 0), (2, 0), OPEN, 5, 1, {}, ice={(1, 0), (2, 0), (3, 0)}) is None


def _heights(*rows) -> TilemapReader:
    t = TilemapReader.__new__(TilemapReader)
    t.elevation = [list(r) for r in rows]
    return t


def test_heights_join_only_through_stairs():
    t = _heights([3, 0, 5, 3, 15, 1])
    step = t.level_step_ok
    assert step((0, 0), (1, 0)) and step((1, 0), (2, 0))              # floor -> stair -> raised
    assert not step((2, 0), (3, 0))                                   # a cliff edge
    assert step((3, 0), (4, 0))                                       # a universal tile
    assert step((4, 0), (5, 0))
    assert _heights([1, 3]).level_step_ok((0, 0), (1, 0))             # water meets ground floor
