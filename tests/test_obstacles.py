"""What is in the way, and what it takes (agent.obstacles) — on small drawn maps."""
from types import SimpleNamespace as NS

import pytest

from agent.obstacles import Survey, item_lines, obstacle_line
from game.constants import Addr

STRENGTH, CUT, SMASH, SURF = 70, 15, 249, 57


def _world(rows, moves=(), badges=0xFF, here=(11, 7)):
    """'@' player, 'B' boulder, 'T' Cut tree, 'R' rock, '~' water, 'P' a person, 'o' an item ball, '#' wall."""
    at = {c: [(x, y) for y, row in enumerate(rows) for x, v in enumerate(row) if v == c] for c in "@BTR~Po"}
    gfx = {Addr.OBJ_GFX_BOULDER: at["B"], Addr.OBJ_GFX_CUT_TREE: at["T"], Addr.OBJ_GFX_ROCK_SMASH: at["R"]}

    def by_gfx(ids):
        return [t for i in ids for t in gfx.get(i, [])]
    reader = NS(read_current_map=lambda: here, read_player_pos=lambda: at["@"][0], read_objects_by_gfx=by_gfx, read_map_objects_by_gfx=by_gfx, read_boulder_tiles=lambda: at["B"],
                read_party=lambda: [NS(move_ids=list(moves))], read_badges=lambda: (8, badges))
    tm = NS(passable_grid=lambda surf=False: ([[v not in "#" and (surf or v != "~") for v in row] for row in rows], len(rows[0]), len(rows)))
    return reader, tm, at


WARDEN = ["#########",
          "#####o###",
          "#@...B..#",
          "#########"]


def test_a_boulder_in_front_of_an_item_is_named_with_what_it_needs():
    reader, tm, at = _world(WARDEN)
    why = Survey(reader, tm).why(at["o"][0], solid=True)
    assert "Strength boulder at (5,2)" in why.text and "HM04" in why.text and "quest('strength')" in why.text and why.lasting
    reader, tm, at = _world(WARDEN, moves=[STRENGTH], badges=0)
    why = Survey(reader, tm).why(at["o"][0], solid=True)
    assert "the Rainbow Badge" in why.text and "HM04" not in why.text and why.lasting


def test_before_the_walk_the_hint_says_it_is_pushed_for_you_and_after_a_failed_one_how_to_reset_it():
    reader, tm, at = _world(WARDEN, moves=[STRENGTH])
    before, after = (Survey(reader, tm).why(at["o"][0], solid=True, tried=t) for t in (False, True))
    assert before.opens and "push it aside for you" in before.text
    assert not after.opens and not after.lasting and "come back in" in after.text


def test_the_observation_lists_reachable_and_blocked_items_apart():
    rows = ["###########", "#o.@..B.o##", "###########"]
    reader, tm, at = _world(rows)
    lines = item_lines(reader, tm, at["o"])
    assert lines[0].startswith("Items on the ground: item ball(s) at (1,1) — call pick_up_items()") and "(8,1)" not in lines[0]
    assert lines[1].startswith("Out of reach for now: item ball at (8,1)") and "Strength boulder at (6,1)" in lines[1]
    assert "needs" in obstacle_line(reader) and "Strength boulder at (6,1)" in obstacle_line(reader)
    reader, tm, at = _world(rows, moves=[STRENGTH])
    lines = item_lines(reader, tm, at["o"])
    assert len(lines) == 1 and "(8,1)" in lines[0] and "push it aside for you" in lines[0]
    assert obstacle_line(_world(["@.o"])[0]) == "" and item_lines(reader, tm, []) == []


@pytest.mark.parametrize("c,move,words", [("T", CUT, "Cut tree at (3,1)"), ("R", SMASH, "Rock Smash rock at (3,1)"), ("~", SURF, "across water")])
def test_every_kind_of_obstacle_is_named(c, move, words):
    rows = ["#######", f"#@.{c}.o#", "#######"]
    reader, tm, at = _world(rows)
    why = Survey(reader, tm).why((5, 1), solid=True)
    assert words in why.text and why.lasting
    reader, tm, at = _world(rows, moves=[move])
    assert not Survey(reader, tm).why((5, 1), solid=True).lasting


def test_a_person_in_the_corridor_and_two_obstacles_at_once():
    reader, tm, at = _world(["#######", "#@.P.o#", "#######"])
    why = Survey(reader, tm, people=at["P"]).why((5, 1), solid=True)
    assert "someone or something at (3,1)" in why.text and not why.lasting
    reader, tm, at = _world(["########", "#@.TB.o#", "########"])
    why = Survey(reader, tm).why((6, 1), solid=True)
    assert "Cut tree at (3,1)" in why.text and "Strength boulder at (4,1)" in why.text


def test_nothing_is_said_when_the_way_is_open():
    reader, tm, at = _world(["#######", "#@....#", "#..Bo.#", "#######"])
    assert Survey(reader, tm).why((4, 2), solid=True) is None and Survey(reader, tm).why((5, 1)) is None


def test_the_other_half_of_a_split_map_names_the_way_in():
    """Route 15's TM18 lies on the upper path: in from Route 14."""
    from knowledge.map_graph import REGION_GRIDS, node_for
    here, item = (3, 33), (20, 6)
    goal = node_for(*here, *item) if len(node_for(*here, *item)) == 3 else node_for(*here, 20, 7)
    rows = REGION_GRIDS[here]
    start = next((x, y) for y in range(len(rows)) for x in range(len(rows[0])) if len(node_for(*here, x, y)) == 3 and node_for(*here, x, y) != goal)
    reader, tm, _at = _world(["@"], here=here)
    reader.read_player_pos = lambda: start
    text = Survey(reader, tm)._other_side((20, 7))
    assert "Route 14" in text or "Route" in text, text


@pytest.mark.parametrize("here,quest", [((1, 51), "silph_co"), ((1, 60), "pokemon_mansion"), ((1, 40), "victory_road")])
def test_a_puzzle_floor_names_the_quest_that_opens_it(here, quest):
    """Its doors, switches and plates open ways the ground does not show: "nothing joins it" would be wrong."""
    reader, tm, _at = _world(["#######", "#@.#.o#", "#######"], here=here)
    survey = Survey(reader, tm)
    assert f"quest('{quest}')" in survey.why((5, 1), solid=True).text and survey.why((5, 1), solid=True, tried=False).opens
