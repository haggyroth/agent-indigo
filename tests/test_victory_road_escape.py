"""Leaving Victory Road, and the rest of one watched run's loops (no emulator): the walk "to step outside and fly" ran the boulder puzzle backwards, the cave autopilot fought wild Pokémon, the
sweep walked in and out of the cave for two hidden items, an Escape Rope sat in the Bag, and shop() was suggested to a run that could afford nothing."""
from types import SimpleNamespace as NS

import pytest

from knowledge.flight import VR_FLOOR_TOLL, cave_toll
from knowledge.map_graph import route_to
from knowledge.shopping import KIT_FLOOR, compute_stock_plan, kit_short

pytest.importorskip("openai")
from agent.lm_studio_client import AgentClient  # noqa: E402
from game.constants import Addr  # noqa: E402
from game.state import GameContext  # noqa: E402

VR_1F, VR_2F, VR_3F, ROUTE_23, PLATEAU_PC = (1, 39), (1, 40), (1, 41), (3, 42), (13, 0)
OUTSIDE_1F = ((3, 42), (5, 29))                       # where a rope lands from the cave entered from the south
TOWNS = {(3, 1): "viridian city", (3, 9): "indigo plateau", (3, 0): "pallet town"}


# ── the toll counts the floor the walk starts on ─────────────────────────────
def test_the_first_floor_warp_of_a_route_that_starts_in_the_cave_is_counted():
    way = route_to((*VR_2F, "0"), (*ROUTE_23, "1"))
    assert way is not None
    assert cave_toll(way, VR_2F) == cave_toll(way) + VR_FLOOR_TOLL
    assert cave_toll(way, (3, 41)) == cave_toll(way)                  # a start outside the cave adds nothing


def _client(here, pos, party_moves=(), bag=None, escape=OUTSIDE_1F, towns=TOWNS):
    c = AgentClient.__new__(AgentClient)
    state = {"map": here, "pos": pos, "used": [], "flew": []}
    c.reader = NS(detect_context=lambda: GameContext.OVERWORLD, read_current_map=lambda: state["map"], read_player_pos=lambda: state["pos"],
                  read_party=lambda: [NS(move_ids=list(party_moves), move_names=[])], read_bag=lambda: dict(bag or {}), read_warp_slot=lambda off: escape)
    c._fly_towns = lambda: dict(towns)

    def out(how):
        state["used"].append(how)
        state["map"], state["pos"] = escape
        return f"Used {how}."
    c._warp_out = out
    c._fly_to = lambda key: (state["flew"].append(key), "Flew to town.")[1]
    return c, state


# ── Escape Rope / Dig ────────────────────────────────────────────────────────
def test_a_long_way_out_of_the_cave_is_taken_by_escape_rope():
    c, st = _client(VR_2F, (4, 18), bag={85: 1})
    note = c._escape_ahead("map:13,0")
    assert st["used"] == ["Escape Rope"] and "saves about" in note


def test_dig_is_used_before_the_rope():
    c, st = _client(VR_2F, (4, 18), party_moves=(91,), bag={85: 1})
    c._escape_ahead("map:13,0")
    assert st["used"] == ["Dig"]


def test_without_a_rope_or_dig_or_outside_a_cave_nothing_is_used():
    for here, pos, bag in ((VR_2F, (4, 18), {}), ((3, 1), (10, 10), {85: 3})):
        c, st = _client(here, pos, bag=bag)
        assert c._escape_ahead("map:13,0") == "" and st["used"] == []


def test_a_rope_is_kept_when_walking_is_no_worse():
    c, st = _client(VR_1F, (11, 18), bag={85: 1}, towns={})          # by the south door: out is a few steps
    assert c._escape_ahead("Route 23") == "" and st["used"] == []
    c, st = _client(VR_2F, (4, 18), bag={85: 1}, towns={})           # no Fly: from outside, the Plateau is the whole cave again
    assert c._escape_ahead("map:13,0") == "" and st["used"] == []


def test_a_rope_that_does_nothing_is_not_tried_again_from_there():
    c, st = _client(VR_2F, (4, 18), bag={85: 1})
    c._warp_out = lambda how: st["used"].append(how) or "Escape Rope had no effect."
    assert c._escape_ahead("map:13,0") == "" and c._escape_ahead("map:13,0") == ""
    assert st["used"] == ["Escape Rope"]


def test_the_cave_is_not_left_when_the_way_on_climbs_back_through_it():
    """From 2F with its switches pressed, to a Plateau never visited: Dig and start again from the south door resets the puzzles, whatever the count of floor warps says."""
    for pos in ((6, 5), (4, 18), (30, 17)):
        c, st = _client(VR_2F, pos, party_moves=(91,), bag={85: 1}, towns={(3, 1): "viridian city"})
        assert c._escape_ahead("Indigo Plateau") == "" and st["used"] == [], pos


# ── "step outside and fly" ───────────────────────────────────────────────────
def test_fly_ahead_does_not_walk_the_cave_backwards_to_step_outside():
    c, st = _client(VR_2F, (30, 17))
    walked = []
    c._go_to = lambda *a, **k: walked.append(a) or ""
    assert c._fly_ahead("map:13,0") == "" and walked == [] and st["flew"] == []


def test_fly_ahead_steps_out_to_the_part_of_the_map_the_route_leaves_by():
    c, st = _client(VR_1F, (11, 18))
    walked = []

    def go(dest, **_k):
        walked.append(dest)
        st["map"], st["pos"] = OUTSIDE_1F
        return "Arrived."
    c._go_to = go
    c._fly_ahead("Cinnabar Island")
    assert walked == ["map:3,42,1"]                                   # the south road, not "Route 23" (which is its north end too)


# ── the cave autopilot plays trainers, never wild Pokémon ─────────────────────
@pytest.mark.parametrize("flags, auto", [(Addr.BATTLE_TYPE_TRAINER, True), (0, False)])
def test_hideout_fight_autopilots_a_trainer_and_hands_a_wild_battle_to_the_model(flags, auto):
    c = AgentClient.__new__(AgentClient)
    fought = []
    c.reader = NS(detect_context=lambda: GameContext.IN_BATTLE)
    c.mgba = NS(read32=lambda _a: flags)
    c._auto_fight = lambda: fought.append(1)
    c._advance_to_control = lambda **_k: None
    c._autopilot_unfinished = lambda: False
    c._quest_battle = lambda call, label: "yours"
    out = c._hideout_fight("quest('victory_road')", "Victory Road", True)
    assert (out is None and fought == [1]) if auto else (out == "yours" and fought == [])


# ── the sweep aims at Route 23's north end, past the cave ─────────────────────
def test_a_route_23_north_target_is_travelled_to_by_its_region():
    c, _st = _client(ROUTE_23, (8, 140))
    assert c._target_region(ROUTE_23, 9, 8) == "0" and c._target_region(ROUTE_23, 3, 18) == "0"
    assert c._target_region(ROUTE_23, 10, 67) is None                  # the south road, from the south road: plain walking
    c, _st = _client(ROUTE_23, (9, 9))
    assert c._target_region(ROUTE_23, 10, 67) == "1"                   # from the north end it is across the cave


# ── the travel kit: ropes and Repels ─────────────────────────────────────────
CINNABAR = {2, 3, 21, 23, 24, 84, 85}


def _plan(money, badges=8, bag=None, sold=CINNABAR, **kw):
    return {ln["item_id"]: ln["qty"] for ln in compute_stock_plan(bag or {}, badges, money, sold, reserve=500, **kw)["lines"]}


def test_ropes_and_repels_are_bought_when_there_is_money_for_them():
    got = _plan(20_000, champion=True)
    assert got[85] == 2 and got[84] >= 4
    assert next(iter(got)) == 85                                       # before the League is beaten or after: the kit is on the list
    before = _plan(20_000)                                             # before the League: after its heals, not instead of them
    assert before[85] == 1 and before[84] >= 1 and before[24] >= 5 and before[21] >= 7     # one of each, after the Revives


def test_no_kit_for_a_thin_purse_a_dig_user_or_a_full_bag():
    assert 85 not in _plan(KIT_FLOOR - 1) and 85 not in _plan(20_000, ropes=False) and 85 not in _plan(20_000, bag={85: 2})
    assert 85 not in _plan(20_000, badges=1, sold={4, 13, 85})


def test_kit_short_says_when_shop_still_has_something_to_buy():
    assert kit_short({}, 8, 20_000) and not kit_short({85: 2, 84: 4}, 8, 20_000)
    assert not kit_short({}, 8, 1_000) and not kit_short({84: 4}, 8, 20_000, ropes=False)


def test_the_plan_never_spends_more_than_it_has():
    for money in (700, 3_500, 8_000, 18_688, 60_000):
        for champion in (False, True):
            plan = compute_stock_plan({}, 8, money, CINNABAR, reserve=500, champion=champion)
            assert plan["total"] == sum(ln["subtotal"] for ln in plan["lines"]) <= money - 500


# ── shop() with nothing it can afford ────────────────────────────────────────
def test_shop_remembers_it_was_broke_even_when_the_plan_came_out_empty():
    from knowledge.shop_stock import SHOPS
    saffron = (14, 5)
    sold = sorted(next(set(i) for b, m, _x, _y, i in SHOPS if (b, m) == saffron))
    c = AgentClient.__new__(AgentClient)
    c.reader = NS(read_money=lambda: 90, read_bag=lambda: {}, read_current_map=lambda: saffron, read_flag=lambda f: False, read_party=lambda: [])
    c.ltm = NS(data={"badges_earned": 8})
    c._viridian_mart_closed = lambda: ""
    c._hyper_mart = c._ball_mart = lambda: None
    c._at_a_shop = lambda: True
    c._clerk_approach = lambda xy: ((2, 5), "Up")
    c._open_buy_menu = lambda a, f: True
    c._close_buy_menu = lambda: None
    c._shop_item_list = lambda: list(sold)
    c._buy_one_item = lambda *a: pytest.fail("nothing is affordable")
    out = c._shop()
    assert c.ltm.data["shop_broke_at"] == 90 and "bought nothing" in out


def test_a_target_missed_three_times_is_given_up():
    c = AgentClient.__new__(AgentClient)
    assert [c._missed_too_often(7) for _ in range(3)] == [False, False, True]
    assert not c._missed_too_often(8)
