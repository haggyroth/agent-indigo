"""tools/playthrough_report: stitching a playthrough's segments together and scoring it — pure functions over small inline logs."""
import json

import pytest

from tools import playthrough_report as pr


def _seg(name, session=None, battles=0, recs=None, **meta):
    journal = {"session_count": session, "total_battles": battles} if session else {}
    return {"name": name, "meta": {"started": "2026-12-01 10:00:00", **meta}, "recs": recs or [], "journal": journal}


# ── lineage ──────────────────────────────────────────────────────────────────

def test_lineage_without_journals_is_linear():
    segs = [_seg("a"), _seg("b"), _seg("c")]
    kept, dead = pr.lineage(segs)
    assert [s["name"] for s in kept] == ["a", "b", "c"] and dead == []


def test_lineage_drops_a_branch_that_was_resumed_over():
    # a(1) -> b(2) -> c(3), then the operator resumed from a's checkpoint: d(2) -> e(3) -> f(4).  b and c are dead branches.
    segs = [_seg("a", 1, 10), _seg("b", 2, 20), _seg("c", 3, 30), _seg("d", 2, 15), _seg("e", 3, 25), _seg("f", 4, 40)]
    kept, dead = pr.lineage(segs)
    assert [s["name"] for s in kept] == ["a", "d", "e", "f"]
    assert [s["name"] for s in dead] == ["b", "c"]


def test_lineage_counts_a_segment_with_no_journal_as_dead():
    segs = [_seg("a", 1, 10), _seg("x"), _seg("b", 2, 20)]
    kept, dead = pr.lineage(segs)
    assert [s["name"] for s in kept] == ["a", "b"] and [s["name"] for s in dead] == ["x"]


# ── per-segment counters ─────────────────────────────────────────────────────

def _tool(name, result="ok", m=(1, 1)):
    return {"kind": "tool", "t": 1, "name": name, "args": "{}", "result": result, "map": list(m)}


def test_battle_handoffs_are_not_refusals():
    recs = [_tool("quest", "A TRAINER battle started at this map on the way to the Pokémon League (you can't flee it)."),
            _tool("use_move", "'Thunderbolt' is not a known move for the active Pokémon right now."),
            _tool("go_to", "Arrived.")]
    m = pr.segment_metrics(recs)
    assert m["refusals"] == 1 and m["battle_handoffs"] == 1 and m["tool_calls"] == 3


def test_league_blackouts_use_the_map_the_player_was_on():
    from knowledge.league_rooms import LEAGUE_ROOM_MAPS
    room = sorted(LEAGUE_ROOM_MAPS)[0]
    recs = [_tool("go_to", m=(3, 3)), {"kind": "ev", "ev": "blackout", "text": "BLACKOUT", "t": 2},
            _tool("quest", m=room), {"kind": "ev", "ev": "blackout", "text": "BLACKOUT", "t": 3}]
    m = pr.segment_metrics(recs)
    assert m["ev:blackout"] == 2 and m["league_blackouts"] == 1


def test_battle_outcomes_split_by_trainer_and_wild():
    ev = lambda o, tr: {"kind": "ev", "ev": "battle_end", "text": f"{o} vs X", "outcome": o, "trainer": tr}
    m = pr.segment_metrics([ev("won", True), ev("won", True), ev("lost", True), ev("won", False), ev("fled", False)])
    assert (m["trainer_won"], m["trainer_lost"], m["wild_won"], m["wild_fled"]) == (2, 1, 1, 1)


def test_empty_rounds_and_cache_are_counted():
    llm = lambda **k: {"kind": "llm", "t": 1, "prompt_tokens": 100, "completion_tokens": 5, "cached_tokens": 60, **k}
    m = pr.segment_metrics([llm(content="", tool_calls=[]), llm(content="hi"), llm(tool_calls=[["go_to", "{}"]], cost_usd=0.01)])
    assert m["empty_rounds"] == 1 and m["llm_calls"] == 3 and m["cached_tokens"] == 180 and m["llm_calls_priced"] == 1


# ── battle quality ───────────────────────────────────────────────────────────

def test_battle_quality_classifies_moves_against_the_foe_types():
    battles = [{"enemy_name": "ONIX", "moves_used": ["Surf", "Tackle", "Growl"], "outcome": "win", "turns": 3, "hp_remaining_pct": 0.9},
               {"enemy_name": "PIDGEY", "moves_used": ["Ember", "Vine Whip"], "outcome": "win", "turns": 2, "hp_remaining_pct": 0.1}]
    q = pr.battle_quality(battles)
    # Surf vs Rock/Ground = super effective; Tackle vs Rock/Ground = resisted; Growl is a status move (skipped);
    # Ember vs Normal/Flying = neutral; Vine Whip vs Normal/Flying = resisted
    assert q["damaging_moves"] == 4
    assert q["super_effective_share"] == 0.25 and q["resisted_or_immune_share"] == 0.5
    assert q["close_win_share"] == 0.5 and q["mean_turns_per_win"] == 2.5


def test_battle_quality_with_no_data_is_none_not_zero():
    q = pr.battle_quality([])
    assert q["super_effective_share"] is None and q["mean_turns_per_win"] is None


# ── scoring ──────────────────────────────────────────────────────────────────

def test_scale_is_linear_clamped_and_direction_aware():
    assert pr._scale(0.97, "trainer_win_rate") == 100.0 and pr._scale(0.55, "trainer_win_rate") == 0.0
    assert pr._scale(0.76, "trainer_win_rate") == 50.0
    assert pr._scale(2.0, "trainer_win_rate") == 100.0 and pr._scale(0.0, "trainer_win_rate") == 0.0
    assert pr._scale(0.0, "refusal_share") == 100.0 and pr._scale(0.5, "refusal_share") == 0.0     # lower is better
    assert pr._scale(None, "refusal_share") is None


def test_log_anchors_are_geometric_midpoints():
    lo, hi = pr.ANCHORS["tokens_to_clear_log"]
    assert pr._scale((lo * hi) ** 0.5, "tokens_to_clear_log") == pytest.approx(50.0, abs=0.1)


def _metrics(**over):
    m = {"outcome": {"cleared": True, "badges": 8, "league_blackouts": 3},
         "battle": {"trainer_win_rate": 0.76, "faints_per_battle": 0.325, "blackouts_per_100_trainer_battles": 7.5, "super_effective_share": 0.4},
         "judgement": {"refusal_share": 0.11, "repeat_calls_per_100": 3.0, "state_poll_per_100": 14.0, "empty_round_share": 0.025},
         "effort": {"steps_vs_scripted": 1.0, "llm_calls": 3000}, "cost": {"total_tokens": 20e6},
         "team": {"avg_level": 61.0, "type_spread": 8.5}, "segments": {}}
    for k, v in over.items():
        m[k].update(v)
    return m


def test_a_clear_scores_100_outcome_and_a_failed_run_scores_its_badges():
    assert pr.score(_metrics())["pillars"]["outcome"] == 100.0
    failed = pr.score(_metrics(outcome={"cleared": False, "badges": 4}))
    assert failed["pillars"]["outcome"] == 30.0


def test_composite_is_the_weighted_mean_and_skips_pillars_with_no_data():
    s = pr.score(_metrics())
    p, w = s["pillars"], pr.WEIGHTS
    assert s["composite"] == pytest.approx(sum(w[k] * p[k] for k in w) / sum(w.values()), abs=0.1)
    s2 = pr.score(_metrics(team={"avg_level": None, "type_spread": None}))
    assert s2["pillars"]["team"] is None
    assert s2["composite"] == pytest.approx(sum(w[k] * s2["pillars"][k] for k in w if k != "team") / (1 - w["team"]), abs=0.1)


def test_weights_sum_to_one():
    assert sum(pr.WEIGHTS.values()) == pytest.approx(1.0)


# ── timeline + rendering ─────────────────────────────────────────────────────

def test_timeline_accumulates_steps_across_segments_and_dedupes_events():
    badge = {"kind": "ev", "ev": "badge", "t": 5, "text": "Boulder Badge #1 — beat Brock!"}
    s1 = _seg("a", recs=[{"kind": "tick", "t": 1, "step": 1}, {"kind": "tick", "t": 4, "step": 2}, badge, {"kind": "tick", "t": 6, "step": 3}])
    s2 = _seg("b", recs=[{"kind": "tick", "t": 1, "step": 1}, {**badge, "t": 2}, {"kind": "ev", "ev": "milestone", "t": 3, "text": "milestone: hall_of_fame"}])
    ev = pr.timeline_events([s1, s2])
    assert [e["kind"] for e in ev] == ["badge", "milestone"]
    assert ev[0]["steps"] == 3 and ev[1]["steps"] == 3 + 1


def test_render_marks_the_better_value_and_never_crashes_on_missing_data():
    base = {"label": "A", "model": "m", "setup": {"vision": False, "temperature": 0.6, "harness": "v1", "started": "x"},
            "segments": {"kept": 1, "dead_branches": 0, "total": 1},
            "outcome": {"cleared": True, "badges": 8, "league_blackouts": 2, "story_beats": 13, "milestones": [], "badge_timeline": []},
            "effort": {"steps": 100, "steps_vs_scripted": 0.05, "llm_calls": 600, "wall_hours": 1.0, "calls_per_step": 6.0},
            "cost": {"total_tokens": 5e6, "cache_hit_rate": 0.8, "usd": 1.0, "usd_incl_dead_branches": 1.0, "dead_branch_tokens": 0},
            "battle": {"trainer_win_rate": 0.9, "faints_per_battle": 0.1, "blackouts": 1, "blackouts_per_100_trainer_battles": 2.0, "super_effective_share": None,
                       "resisted_or_immune_share": None, "close_win_share": None},
            "judgement": {"refusal_share": 0.01, "repeat_calls_per_100": 0.0, "state_poll_per_100": 3.0, "empty_rounds": 0, "raw_input_share": 0.0, "top_refusals": []},
            "team": {"avg_level": 60.0, "type_spread": 8, "dex_owned": None, "catches": 0, "evolutions": 0, "party": ["Pikachu L60"]},
            "score": {"pillars": {k: 50.0 for k in pr.WEIGHTS}, "composite": 50.0}}
    other = json.loads(json.dumps(base))
    other["label"] = "B"
    other["battle"]["trainer_win_rate"] = 0.8
    md = pr.render_markdown([base, other])
    assert "| Trainer win rate (won / (won + lost)) | **90.0%** | 80.0% |" in md
    assert "n/a" in md and "Reading this comparison" in md


def test_manifest_in_the_repo_parses_and_names_real_fields():
    mf = json.loads((pr.DEFAULT_MANIFEST).read_text())["playthroughs"]
    assert len(mf) >= 2
    for p in mf:
        assert {"name", "model", "first", "last", "clear_segment"} <= set(p) and p["first"] <= p["clear_segment"] <= p["last"]


def test_load_segments_is_not_tied_to_one_year(tmp_path):
    for name in ("20261230-235959", "20270101-000001", "20270301-000000"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "run.jsonl").write_text("")
    manifest = {"first": "20261230-000000", "last": "20270201-000000"}
    assert [s["name"] for s in pr.load_segments(manifest, tmp_path)] == ["20261230-235959", "20270101-000001"]
