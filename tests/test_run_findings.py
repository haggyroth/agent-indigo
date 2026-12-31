"""Regressions for the faults found in the 2026-12-28 run through Victory Road: a tutor trip that looped, item balls "not there", an unfinished
autopilot fight taken for a win, battle replies that lied, a half-reported heal and a shop that bought Ultra Balls ahead of the League."""
from types import SimpleNamespace as NS

import pytest

pytest.importorskip("openai")

from agent.lm_studio_client import AgentClient   # noqa: E402
from game.constants import Addr   # noqa: E402
from game.state import GameContext, PokemonStatus   # noqa: E402
from knowledge import sweeps   # noqa: E402
from knowledge.battle import shift_switch_offer   # noqa: E402
from knowledge.shop_stock import SHOPS   # noqa: E402
from knowledge.shopping import LEAGUE_BALL_FLOOR, compute_shopping_list, compute_stock_plan   # noqa: E402
from knowledge.vr_data import FLOORS as VR_FLOORS   # noqa: E402

VR_2F = (1, 40)


def mon(level, nick, hp=50, mx=50, status="healthy"):
    return PokemonStatus(slot=0, level=level, current_hp=hp, max_hp=mx, status=status, species_id=level, species_name="Mon", nickname=nick)


def bare(**attrs):
    c = AgentClient.__new__(AgentClient)
    for name, value in attrs.items():
        setattr(c, name, value)
    return c


# ── the move tutor on Victory Road ──────────────────────────────────────────────────────────────────────────────────
def test_a_trip_to_a_victory_road_tutor_is_planned_with_the_boulders():
    assert VR_2F in VR_FLOORS
    planned = []
    c = bare(reader=NS(read_current_map=lambda: VR_2F, read_player_pos=lambda: (3, 3)))
    c._route_victory = lambda targets, goal, call: (planned.append(goal) or ("there", goal, ""))
    c._go_to = lambda *a, **k: pytest.fail("the ordinary walker cannot push a boulder")
    c._approach_adjacent = lambda x, y: True
    assert c._walk_to_giver(VR_2F, (7, 8), "the tutor", "Victory Road 2F", "tutor('Double-Edge')") == ""
    assert planned == [("tutor", 0, VR_2F, 7, 8)]


def test_a_tutor_trip_that_cannot_move_hands_over_the_reason_and_not_call_again():
    trips = []
    c = bare(reader=NS(read_current_map=lambda: (3, 1), read_player_pos=lambda: (3, 3)), _battle_is_on=lambda: False)
    c._go_to = lambda *a, **k: (trips.append(1) or "A boulder is in the way of the path.")
    out = c._walk_to_giver((3, 2), (7, 8), "the tutor", "Pewter City", "tutor('Double-Edge')")
    assert out == "Can't reach the tutor (Pewter City): A boulder is in the way of the path." and len(trips) == 2


# ── item balls too far off to be loaded ─────────────────────────────────────────────────────────────────────────────
def test_the_item_balls_of_a_map_come_from_the_games_flags():
    area = next(name for name, a in sweeps.AREAS.items() if a.get("item_pos"))
    flag, key, x, y = sweeps.AREAS[area]["item_pos"][0]
    assert (flag, x, y) in sweeps.open_items(tuple(key), lambda f: False)
    assert (flag, x, y) not in sweeps.open_items(tuple(key), lambda f: f == flag)


def test_pick_up_items_walks_to_a_ball_the_game_has_not_loaded():
    taken = set()
    c = bare(reader=NS(detect_context=lambda: GameContext.OVERWORLD, read_current_map=lambda: (3, 1), read_player_pos=lambda: (0, 0),
                       read_item_ball_tiles=lambda: [], read_flag=lambda f: f in taken),
             _completion_run=lambda: False, _pick_hidden_here=lambda: [])

    def pick(x, y, flag=None):
        taken.add(flag)
        return f"item at {x},{y}", ""
    c._pick_ball = pick
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(sweeps, "open_items", lambda here, read: [(f, f, 40) for f in (901, 902) if not read(f)])
        out = c._pick_up_items()
    assert "item at 901,40" in out and "item at 902,40" in out


# ── an autopilot fight that did not finish ──────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("context,outcome,unfinished", [
    (GameContext.IN_BATTLE, 0, True),
    (GameContext.IN_MENU, 0, True),                       # the forced party screen: not "in battle", and the fight is not over
    (GameContext.OVERWORLD, Addr.B_OUTCOME_WON, False),
])
def test_a_fight_is_over_only_when_the_game_has_recorded_how(context, outcome, unfinished):
    c = bare(reader=NS(detect_context=lambda: context), mgba=NS(read8=lambda a: outcome))
    assert c._autopilot_unfinished() is unfinished


# ── what a trainer used ─────────────────────────────────────────────────────────────────────────────────────────────
def _with_items(told=(22, 23)):
    return bare(_foe_items_seen=((1, 2), told))


def test_an_item_the_trainer_used_in_this_turn_is_told_once():
    c = _with_items()
    assert "used a Super Potion" in c._foe_item_note("use_move", "Used Tackle. [foe 40/62]", held=(23,))
    assert c._foe_item_note("use_move", "Used Tackle.", held=(23,)) == ""


def test_an_item_is_told_with_the_turn_it_is_used_in_not_the_one_before():
    """The trainer takes the item off its list while the turn is being chosen, so it is already gone at the end of the call BEFORE the one that plays it."""
    on_list = [22]
    c = bare(_foe_items_seen=None, _battle_is_on=lambda: True, mgba=NS(read32=lambda a: Addr.BATTLE_TYPE_TRAINER),
             reader=NS(read_enemy_party=lambda: [NS(personality=1)], read_foe_trainer_items=lambda: list(on_list)))
    held = c._foe_items_watch()
    on_list.clear()                                                  # chosen for the NEXT turn while this one finished
    assert c._foe_item_note("use_move", "Used Earthquake. [foe 7/132]", held) == ""
    held = c._foe_items_watch()
    assert "used a Super Potion" in c._foe_item_note("use_move", "Used Earthquake. [foe 8/132]", held)


@pytest.mark.parametrize("name,result", [
    ("heal", "Healed."),
    ("use_move", "'Tackle' is not a known move."),
    ("switch_pokemon", "Switched in Venusaur. It was a FREE switch."),
])
def test_no_item_is_reported_for_a_call_that_played_no_turn(name, result):
    assert _with_items()._foe_item_note(name, result, held=()) == ""


# ── own HP after the foe blew itself up ─────────────────────────────────────────────────────────────────────────────
def test_the_reply_carries_our_hp_after_the_foes_self_destruct_has_landed():
    hp = {"now": 109}
    words = {Addr.BATTLE_MON0_SPECIES: 3, Addr.BATTLE_MON0_SPECIES + 0x2C: 146}
    c = bare(reader=NS(read_enemy_lead=lambda: NS(current_hp=0, max_hp=90, species_name="Geodude"), read_active_battle_hp=lambda: hp["now"]),
             mgba=NS(read16=lambda a: words[a], tick=lambda n: None), _await_turn_end=lambda: None, _ours_is_down=lambda: False, _double=lambda: False)
    c.reader.detect_context = lambda: GameContext.IN_BATTLE

    def settle():
        hp["now"] = 40
        return "Battle is over."
    c._battle_settle = settle
    out = c._turn_summary()
    assert "yours 40/146" in out and "109/146" not in out


# ── healing inside Victory Road ─────────────────────────────────────────────────────────────────────────────────────
def test_a_heal_from_the_bag_says_who_it_left_hurt_sick_or_fainted():
    c = bare(reader=NS(read_party=lambda: [mon(50, "Whole"), mon(50, "Scratched", hp=30), mon(50, "Zapped", status="paralyzed"), mon(50, "Out", hp=0)]))
    note = c._not_full_note()
    assert "Scratched 30/50" in note and "Zapped paralyzed" in note and "Out fainted" in note and "Whole" not in note
    assert bare(reader=NS(read_party=lambda: [mon(50, "Whole")]))._not_full_note() == ""


# ── the free switch is the model's ──────────────────────────────────────────────────────────────────────────────────
def test_the_free_switch_offer_does_not_suggest_a_trainee_the_trainers_team_would_crush():
    party = [mon(50, "Ace"), mon(30, "Small")]
    assert "switch_pokemon('Small')" in shift_switch_offer(party, 0, 2, 30, None, [30, 32])
    assert "switch_pokemon('Small')" not in shift_switch_offer(party, 0, 2, 30, None, [30, 45])


def test_nothing_switches_the_model_out_on_its_own():
    assert not hasattr(AgentClient, "_shift_to_trainee")


# ── League healing before balls ─────────────────────────────────────────────────────────────────────────────────────
CINNABAR = set(next(items for b, m, _x, _y, items in SHOPS if (b, m) == (12, 7)))


def _plan(money, champion=False, bag=None):
    plan = compute_stock_plan(bag or {}, 8, money, CINNABAR, reserve=500, legends=True, champion=champion)
    return [line["item_id"] for line in plan["lines"]], {line["item_id"]: line["qty"] for line in plan["lines"]}


def test_before_the_league_the_revives_and_hyper_potions_are_bought_first():
    order, qty = _plan(92_492)
    assert order.index(24) < order.index(2) and order.index(21) < order.index(2)
    assert qty[24] >= 5 and qty[21] >= 12 and LEAGUE_BALL_FLOOR <= qty[2] < 25


def test_a_thin_wallet_before_the_league_buys_no_balls_at_the_heals_expense():
    _order, qty = _plan(18_688)
    assert qty[24] >= 5 and qty[21] >= 7 and qty.get(2, 0) <= LEAGUE_BALL_FLOOR


def test_a_champion_hunting_legends_still_takes_the_full_stock_of_balls():
    _order, qty = _plan(92_492, champion=True)
    assert qty[2] >= 40


def test_the_late_shopping_estimate_lists_balls_last():
    lines = compute_shopping_list({}, 8, 500_000, legends=True)["lines"]
    assert lines[-1]["item_id"] == 2 and lines[-1]["qty"] == 40
