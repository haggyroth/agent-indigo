"""What a tool says when something else happened first: a battle on the way to an item, a battle won before a switch, a place named by our own region tags."""
from types import SimpleNamespace as NS

import pytest

pytest.importorskip("openai")
from agent.events import OUTCOME_LABELS, battle_outcome_label   # noqa: E402
from agent.lm_studio_client import AgentClient                  # noqa: E402
from agent.obstacles import Blocked                             # noqa: E402
from game.constants import Addr                                 # noqa: E402
from game.state import GameContext                              # noqa: E402
from knowledge.map_graph import REGION_GRIDS, find_part, part_name   # noqa: E402


def _walker(ctx, trainer=False):
    """A client whose walk to an item ended with the screen `ctx`."""
    c = AgentClient.__new__(AgentClient)
    c.reader = NS(detect_context=lambda: ctx, read_player_pos=lambda: (0, 0), read_current_map=lambda: (3, 27), read_flag=lambda f: False)
    c.mgba = NS(read32=lambda a: Addr.BATTLE_TYPE_TRAINER if trainer else 0, tick=lambda n: None)
    c._blocked_why = lambda t, solid=False: Blocked("a Cut tree at (9,9) is in the way", True)
    return c


@pytest.mark.parametrize("trainer,kind", [(False, "a wild battle"), (True, "a TRAINER battle")])
def test_a_battle_on_the_way_is_the_reason_not_the_way(trainer, kind):
    said = _walker(GameContext.IN_BATTLE, trainer)._stopped_by((5, 6))
    assert said == f"{kind} started before you got to the item at (5,6)"


def test_a_scene_on_the_way_is_named_and_a_free_field_is_not():
    assert "a dialogue or a scene started" in _walker(GameContext.DIALOG_OPEN)._stopped_by((5, 6))
    assert _walker(GameContext.OVERWORLD)._stopped_by((5, 6)) == ""


def test_a_hidden_item_that_is_out_of_reach_says_why():
    """The completionist's list of hidden items gave "couldn't reach the item at (67,17)" and nothing else."""
    c = _walker(GameContext.OVERWORLD)
    c._take_hidden = lambda flag, x, y, item, under: ("", f"couldn't reach the item at ({x},{y})")
    got, problems = c._pick_every_hidden_here()
    assert not got and problems and all(p.endswith(": a Cut tree at (9,9) is in the way") for p in problems)


def test_walk_to_during_a_battle_says_so_before_looking_for_a_way():
    assert _walker(GameContext.IN_BATTLE)._walk_to_tool(5, 6).startswith("You're in a battle")
    c = _walker(GameContext.IN_BATTLE)
    c._blocker_battle = lambda x, y: f"battle on the way to ({x},{y})"
    assert c._with_reason("Stopped at (1,1) while heading to (5,6).", (5, 6)) == "battle on the way to (5,6)"


def _ended(outcome, ctx):
    c = AgentClient.__new__(AgentClient)
    c.reader, c.mgba = NS(detect_context=lambda: ctx), NS(read8=lambda a: outcome)
    c._after_battle = lambda: ""
    return c


def test_an_action_that_comes_after_the_battle_says_the_battle_ended():
    assert _ended(1, GameContext.TRANSITIONING)._battle_ended_first("No switch was made") == \
        "No switch was made: the battle ended first (won). You are back on the field."
    assert _ended(0, GameContext.IN_BATTLE)._battle_ended_first("No switch was made") == ""


def test_the_party_menu_is_not_taken_for_open_when_the_battle_has_ended():
    c = _ended(1, GameContext.TRANSITIONING)
    c.mgba.read32 = lambda a: Addr.CB2_OVERWORLD                      # not CB2_BATTLE: this used to count as "the party screen is coming up"
    assert c._open_party_menu() is False


def test_outcome_labels_follow_the_games_numbers():
    codes = {Addr.B_OUTCOME_WON: "won", Addr.B_OUTCOME_LOST: "lost", Addr.B_OUTCOME_DREW: "drew", Addr.B_OUTCOME_RAN: "fled", Addr.B_OUTCOME_MON_FLED: "foe fled",
             Addr.B_OUTCOME_PLAYER_TELEPORTED: "broken off", Addr.B_OUTCOME_CAUGHT: "caught", Addr.B_OUTCOME_NO_SAFARI_BALLS: "out of Safari Balls",
             Addr.B_OUTCOME_FORFEITED: "forfeited", Addr.B_OUTCOME_MON_TELEPORTED: "foe teleported"}
    assert codes == OUTCOME_LABELS and sorted(codes) == list(range(1, 11))
    assert all(battle_outcome_label(n) == word for n, word in codes.items())


def test_the_run_report_counts_every_outcome_label():
    from tools.analyze_run import timeline
    recs = [{"kind": "ev", "ev": "battle_end", "text": f"{word} vs PIDGEY L4"} for word in OUTCOME_LABELS.values()]
    assert timeline(recs)["battles"] == {word: 1 for word in OUTCOME_LABELS.values()}


def test_every_part_of_a_split_map_has_a_name_that_go_to_takes_back():
    for mp, rows in REGION_GRIDS.items():
        for tag in {c for row in rows for c in row if c != "#"}:
            name = part_name(mp, tag)
            assert find_part(name) == (*mp, tag), name
    assert part_name((3, 38), "E") == "Route 20 (east part)" and part_name((3, 0)) == "Pallet Town"
    assert find_part("Route 4") is None and find_part("Nowhere (east part)") is None


def test_a_quest_that_travels_by_address_names_the_place():
    """A sweep said "Can't reach map:3,35: …"."""
    c = AgentClient.__new__(AgentClient)
    c.reader = NS(read_current_map=lambda: (3, 0), read_player_pos=lambda: (1, 1), detect_context=lambda: GameContext.OVERWORLD)
    c._go_to = lambda *a, **k: "Can't get there: the road is shut."
    out = str(c._go_to_map_tuple((3, 35), "map:3,35", "quest('sweep')"))
    assert "Route 17" in out and "map:" not in out, out


def test_a_gift_errand_names_the_place_too():
    c = AgentClient.__new__(AgentClient)
    c.reader = NS(read_current_map=lambda: (3, 0), detect_context=lambda: GameContext.OVERWORLD)
    c._gift_nick_wanted = lambda: False
    c._go_to = lambda *a, **k: "Can't get there: No route."
    out = c._gift_errand("quest('old_amber')", "map:6,0", (6, 0), [], 0, "the scientist", False)
    assert out.startswith("Can't reach Pewter Museum 1F"), out


def test_a_text_box_beside_the_item_is_its_answer_and_not_a_scene():
    """A full Bag: the game says there is no room. Nothing stopped the walk."""
    c = _walker(GameContext.DIALOG_OPEN)
    c.reader.read_inventory = lambda: {}
    c._approach_adjacent, c._press_item = lambda x, y: True, lambda *a, **k: False
    assert c._pick_ball_here(5, 6, False, None) == ("", "the item at (5,6) didn't respond")
