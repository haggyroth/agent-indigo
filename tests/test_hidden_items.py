"""Hidden items worth walking to (#276): the filter, the per-map lookup and the 'taken' bookkeeping (no emulator)."""
from types import SimpleNamespace as NS

import pytest

from knowledge.hidden_items import hidden_on, worthwhile


def test_the_filter_keeps_what_changes_a_run_and_drops_the_filler():
    keep = ["Rare Candy (hidden)", "Pp Up (hidden)", "Max Revive (hidden)", "Full Restore (hidden)", "Nugget (hidden)", "Protein (hidden)", "Ether (hidden)",
            "Big Mushroom (hidden)", "Moon Stone (hidden)", "Tm46", "Ultra Ball (hidden)"]
    drop = ["Potion (hidden)", "Antidote (hidden)", "Chesto Berry (hidden)", "Lava Cookie (hidden)", "Tinymushroom (hidden)", "Poké Ball (hidden)", "Tmx"]
    assert all(worthwhile(n) for n in keep), [n for n in keep if not worthwhile(n)]
    assert not any(worthwhile(n) for n in drop), [n for n in drop if worthwhile(n)]


def test_route_9_lists_its_two_hidden_items_and_taken_ones_drop_out():
    assert hidden_on((3, 27)) == [("Ether", 15, 7), ("Rare Candy", 63, 2)]
    assert hidden_on((3, 27), taken={"3/27/15/7"}) == [("Rare Candy", 63, 2)]
    assert hidden_on((3, 27), taken={"3/27/15/7", "3/27/63/2"}) == []
    assert hidden_on((3, 0)) == [] and hidden_on((99, 99)) == []                 # no worthwhile hidden item / unknown map
    assert all(n.count("(hidden)") == 0 for n, _x, _y in hidden_on((1, 2)))      # the '(hidden)' tag is stripped from the name


pytest.importorskip("openai")
from agent.lm_studio_client import AgentClient   # noqa: E402


def client(results):
    c = AgentClient.__new__(AgentClient)
    c.ltm = NS(data={})
    c.reader = NS(read_current_map=lambda: (3, 27), detect_context=lambda: __import__("game.state", fromlist=["x"]).GameContext.OVERWORLD)
    calls = []

    def pick(x, y, hidden=False):
        calls.append((x, y, hidden))
        return results[(x, y)]
    c._pick_ball = pick
    return c, calls


def test_hidden_pickups_are_marked_taken_when_collected_or_empty_but_not_when_unreachable():
    c, calls = client({(15, 7): ("Ether", ""), (63, 2): ("", "couldn't reach the item at (63,2)")})
    assert c._pick_hidden_here() == ["Ether (hidden)"]
    assert c.ltm.data["hidden_taken"] == ["3/27/15/7"]                           # the unreachable one is NOT written off
    c._pick_hidden_here()
    assert [x for x, _y, _h in calls] == [15, 63, 63] and all(h for _x, _y, h in calls)
    c2, _ = client({(15, 7): ("", "the item at (15,7) didn't respond"), (63, 2): ("Rare Candy", "")})
    assert c2._pick_hidden_here() == ["Rare Candy (hidden)"]
    assert sorted(c2.ltm.data["hidden_taken"]) == ["3/27/15/7", "3/27/63/2"]      # an empty tile is remembered too


def test_every_hidden_item_of_an_area_has_a_tile():
    from knowledge import sweeps
    from knowledge.area_sweeps import AREAS
    for area, d in AREAS.items():
        assert sorted(f for f, *_ in sweeps.area_hidden(area)) == sorted(d["hidden"]), area


def test_the_game_flags_say_what_still_lies_on_a_map():
    from knowledge import sweeps
    assert [(x, y, item) for _f, x, y, item, _u in sweeps.open_hidden((3, 47), lambda f: False) if item == "PP Max"] == [(16, 28, "PP Max")]
    assert sweeps.open_hidden((3, 47), lambda f: True) == []
    assert sum(1 for r in sweeps.open_hidden((10, 14), lambda f: False) if r[3] == "Coins") == 12
    assert ((10, 14), 12) in sweeps.hidden_outside_areas(lambda f: False) and sweeps.hidden_outside_areas(lambda f: True) == []


def test_hidden_items_join_the_objective_list_only_when_they_count():
    from knowledge import objectives, sweeps
    area = "Viridian Forest"
    from knowledge.area_sweeps import AREAS
    done = set(AREAS[area]["trainers"]) | set(AREAS[area]["items"])                 # everything but its two hidden items

    def game(hidden):
        return objectives.Game(flag=lambda f: f in done, var=lambda v: 0, badges=0, owned=frozenset(), here=(1, 0), hidden=hidden)

    assert objectives.area_objective(area, game(False)) is None
    assert objectives.area_objective(area, game(True)).left == "2 hidden items"
    assert not [o for o in objectives.objectives(game(False)) if o.kind == "hidden"]
    outside = [o for o in objectives.objectives(game(True)) if o.kind == "hidden"]
    assert len(outside) == len(sweeps.hidden_outside_areas(lambda f: f in done)) and all(o.call == ("" if o.needs else "pick_up_items()") for o in outside)             # an island the ferry does not reach yet offers no call
