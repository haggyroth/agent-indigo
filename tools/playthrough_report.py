"""Score whole playthroughs and compare them: the model-evaluation report.

    python -m tools.playthrough_report [--manifest docs/reports/playthroughs.json] [--json] [--out docs/reports/hall-of-fame-comparison.md]

`tools/analyze_run.py` reads ONE run (one `run.jsonl`).  A playthrough is many of them: a model is stopped and resumed dozens of times between the title screen and
the Hall of Fame, and some of those runs are dead branches (resumed from an older checkpoint, so their work was thrown away).  This module stitches the segments of
one playthrough together, measures it on six pillars and prints the raw numbers next to a 0-100 score for each, so two models (or one model on two harness versions)
can be compared by what they did, not by which segment someone happened to look at.

Pillars (weights in `WEIGHTS`; each is built from the raw metrics listed in docs/performance-metrics.md):
  outcome      did it clear the game (else: how many badges)
  battle       trainer win rate, faints and blackouts per battle, League whiteouts, how many of its attacks were super-effective
  judgement    refusals, repeated identical calls, state-polling, empty LLM rounds (what the tools said "no" to)
  efficiency   decision steps and wall-clock against the model-free scripted chain
  cost         tokens to clear (dollars and dead-branch waste are reported but not scored: they depend on the operator and the harness, not the model)
  team         what it clears the game WITH: level, type spread, dex, evolutions

Everything below `main()` is a pure function over parsed records, so it is unit-tested on small inline logs (tests/test_playthrough_report.py).
The scores are a tracking tool, not a verdict: the anchors are in `ANCHORS`, they are provisional, and with two playthroughs they are a design, not a calibration.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from tools import analyze_run

ROOT = Path(__file__).resolve().parent.parent
RUNS = ROOT / "logs" / "runs"
DEFAULT_MANIFEST = ROOT / "docs" / "reports" / "playthroughs.json"

WEIGHTS = {"outcome": 0.25, "battle": 0.20, "judgement": 0.20, "efficiency": 0.15, "cost": 0.10, "team": 0.10}

# (worst, best) anchors: a raw value at `worst` scores 0, at `best` scores 100, linear between (log scale where the name ends in "_log").
ANCHORS = {
    "trainer_win_rate": (0.55, 0.97),         # won / (won + lost) against trainers
    "faints_per_battle": (0.60, 0.05),        # own Pokemon fainted per decisive battle
    "blackouts_per_100_trainer_battles": (15.0, 0.0),
    "league_whiteouts": (20.0, 0.0),          # whiteouts inside the Elite Four / Champion rooms before the clear (each one re-runs the League)
    "super_effective_share": (0.20, 0.60),    # of the damaging moves it used
    "refusal_share": (0.20, 0.02),            # tool results that read as the tool saying no, over all tool calls
    "repeat_calls_per_100": (6.0, 0.0),       # calls inside runs of >=3 identical (tool, args, result)
    "state_poll_per_100": (25.0, 3.0),        # read_game_state calls per 100 tool calls (the state is already in every observation)
    "empty_round_share": (0.05, 0.0),
    "steps_vs_scripted_log": (8.0, 1.0),      # steps / the scripted chain's steps: 1x = as fast as the model-free chain, 8x or worse = 0
    "llm_calls_log": (30000, 3000),           # LLM calls to clear (the harness drives the emulator; the calls are the model's thinking)
    "tokens_to_clear_log": (500e6, 20e6),
    "avg_party_level": (50.0, 72.0),
    "type_spread": (6, 11),                   # distinct types across the final party's members
}
SCRIPTED_STEPS = 1937                         # tools/scripted_run.py --chain reference run (docs/live-ci.md): the model-free floor

# A skill handing control back because a battle started is the harness working as designed, not the tool saying no (analyze_run counts it as a refusal on purpose: it is
# the "why did this call stop" list).  A model's judgement is not measured by how often a wild Pokemon interrupts it.
_HANDOFF = re.compile(r"^a (trainer|wild)\b.*\b(battle started|appeared)\b", re.I)
_BATTLE_OUTCOME = re.compile(r"^(?P<o>won|lost|fled|caught|drew|ended)\b")


# ── loading ──────────────────────────────────────────────────────────────────────────────────────

def _parse_ts(s: str | None) -> datetime | None:
    try:
        return datetime.fromisoformat(s.replace(" ", "T")) if s else None
    except ValueError:
        return None


def load_segments(manifest: dict, runs_dir: Path = RUNS) -> list[dict]:
    """The run directories of one playthrough, oldest first: those between `first` and `last` (inclusive, by name) written by `model`."""
    out = []
    for d in sorted(runs_dir.glob("*")):          # every run directory: the manifest's first/last bound the playthrough (a hard-coded year dropped a 2027 run)
        if not (manifest["first"] <= d.name <= manifest["last"]) or not (d / "run.jsonl").exists():
            continue
        try:
            meta = json.loads((d / "meta.json").read_text())
        except (OSError, ValueError):
            meta = {}
        if manifest.get("model") and meta.get("model") != manifest["model"]:
            continue
        recs = analyze_run.load(d / "run.jsonl")
        journal = d.parents[1] / "journals" / f"run-{d.name}" / "progress.json"
        j = {}
        if journal.exists():
            try:
                j = json.loads(journal.read_text())
            except (OSError, ValueError):
                j = {}
        out.append({"name": d.name, "meta": meta, "recs": recs, "journal": j})
    return out


def lineage(segments: list[dict]) -> tuple[list[dict], list[dict]]:
    """(kept, dead): follow the journals' session counter back from the last segment, so a run that was resumed from an older checkpoint (its successors were
    thrown away) is a dead branch.  A segment's journal holds the state at its end: session N's parent is the newest earlier segment with session N-1 and no more battles.
    A run with no journal (it stopped before saving one) is never a parent, so it counts as dead.  With no journal on the last segment (the runs before per-save
    journals, 2026-11-29) the chain is taken as linear."""
    if not segments or not segments[-1]["journal"].get("session_count"):
        return segments, []
    kept = [segments[-1]]
    while True:
        cur = kept[-1]
        want = cur["journal"]["session_count"] - 1
        if want < 1:
            break
        earlier = [s for s in segments if s["name"] < cur["name"] and s["journal"].get("session_count") == want
                   and (s["journal"].get("total_battles") or 0) <= (cur["journal"].get("total_battles") or 0)]
        if not earlier:
            break
        kept.append(earlier[-1])
    kept.reverse()
    names = {s["name"] for s in kept}
    return kept, [s for s in segments if s["name"] not in names]


# ── raw metrics ──────────────────────────────────────────────────────────────────────────────────

def _effectiveness(move: str, foe: str) -> float | None:
    """Multiplier of `move` against the foe species, or None for a status move / an unknown move or species."""
    from knowledge import leafgreen_data as lg
    from knowledge.type_chart import get_effectiveness
    if move in lg.STATUS_MOVES or lg.MOVE_POWER.get(move, 1) == 0:
        return None
    mt = lg.MOVE_TYPE.get(move)
    ft = lg.POKEMON_TYPES.get((foe or "").upper())
    if not mt or not ft:
        return None
    m = 1.0
    for t in ft:
        m *= get_effectiveness(mt, t)
    return m


def battle_quality(battles: list[dict]) -> dict:
    """Move choice and battle shape from the battle journal (`battles.jsonl`): how many of the damaging moves were super effective / resisted, turns and HP left."""
    se = ne = nve = imm = 0
    wins = [b for b in battles if b.get("outcome") == "win"]
    for b in battles:
        for mv in b.get("moves_used") or []:
            e = _effectiveness(mv, b.get("enemy_name"))
            if e is None:
                continue
            if e == 0:
                imm += 1
            elif e > 1:
                se += 1
            elif e < 1:
                nve += 1
            else:
                ne += 1
    total = se + ne + nve + imm
    close = sum(1 for b in wins if (b.get("hp_remaining_pct") or 1) < 0.25)
    return {"damaging_moves": total, "super_effective_share": round(se / total, 3) if total else None,
            "resisted_or_immune_share": round((nve + imm) / total, 3) if total else None,
            "mean_turns_per_win": round(sum(b.get("turns") or 0 for b in wins) / len(wins), 2) if wins else None,
            "close_win_share": round(close / len(wins), 3) if wins else None, "journal_battles": len(battles)}


def segment_metrics(recs: list[dict]) -> dict:
    """The additive counters of one run.log (everything a playthrough sums over its segments)."""
    c: Counter = Counter()
    ticks = [r for r in recs if r.get("kind") == "tick"]
    llm = [r for r in recs if r.get("kind") == "llm"]
    tools = [r for r in recs if r.get("kind") == "tool"]
    end = next((r for r in reversed(recs) if r.get("kind") == "end"), {})
    c["steps"] = ticks[-1].get("step", 0) if ticks else 0
    c["seconds"] = round(max((r.get("t", 0) for r in recs), default=0), 1)
    c["llm_calls"] = len(llm)
    c["prompt_tokens"] = sum(r.get("prompt_tokens") or 0 for r in llm)
    c["completion_tokens"] = sum(r.get("completion_tokens") or 0 for r in llm)
    c["cached_tokens"] = sum(r.get("cached_tokens") or 0 for r in llm)
    c["cost_recorded"] = round(sum(r.get("cost_usd") or 0 for r in llm), 6)
    c["llm_calls_priced"] = sum(1 for r in llm if r.get("cost_usd") is not None)
    c["empty_rounds"] = sum(1 for r in llm if not (r.get("content") or "").strip() and not r.get("tool_calls"))
    c["tool_calls"] = len(tools)
    for r in tools:
        c["tool:" + (r.get("name") or "?")] += 1
    from knowledge.league_rooms import LEAGUE_ROOM_MAPS
    here = None
    for r in recs:
        if r.get("map") and r.get("kind") in ("tick", "tool"):
            here = tuple(r["map"])
        if r.get("kind") == "ev":
            c["ev:" + (r.get("ev") or "?")] += 1
            if r.get("ev") == "blackout" and here in LEAGUE_ROOM_MAPS:
                c["league_blackouts"] += 1
            if r.get("ev") == "battle_end":
                m = _BATTLE_OUTCOME.match(r.get("outcome") or r.get("text") or "")
                c[("trainer_" if r.get("trainer") else "wild_") + (m.group("o") if m else "other")] += 1
    groups = analyze_run.refusals(recs, top=10_000)["groups"]
    c["refusals"] = sum(g["count"] for g in groups if not _HANDOFF.match(g["text"]))
    c["battle_handoffs"] = sum(g["count"] for g in groups if _HANDOFF.match(g["text"]))
    c["repeat_calls"] = sum(x["length"] for x in analyze_run.loops(recs)["repeats"])
    c["state_polls"] = c["tool:read_game_state"]
    c["watchdog_stops"] = sum(1 for r in recs if r.get("kind") == "watchdog")
    c["end:" + str(end.get("reason"))] += 1
    return dict(c)


def timeline_events(segments: list[dict]) -> list[dict]:
    """Badges, milestones and the League clear in play order with the cumulative steps / LLM calls / seconds at that point."""
    out, steps0, calls0, sec0 = [], 0, 0, 0.0
    seen = set()
    for s in segments:
        ticks = [r for r in s["recs"] if r.get("kind") == "tick"]
        llm_t = [r.get("t", 0) for r in s["recs"] if r.get("kind") == "llm"]
        for r in s["recs"]:
            if r.get("kind") != "ev" or r.get("ev") not in ("badge", "milestone"):
                continue
            key = (r["ev"], re.sub(r"\W+", " ", r.get("text", ""))[:60])
            if key in seen:
                continue
            seen.add(key)
            step = next((x["step"] for x in ticks if x.get("t", 0) >= r.get("t", 0)), ticks[-1]["step"] if ticks else 0)
            out.append({"kind": r["ev"], "text": r.get("text", "")[:90], "segment": s["name"], "steps": steps0 + step,
                        "llm_calls": calls0 + sum(1 for t in llm_t if t <= r.get("t", 0)), "seconds": round(sec0 + r.get("t", 0))})
        m = segment_metrics(s["recs"])
        steps0 += m["steps"]
        calls0 += m["llm_calls"]
        sec0 += m["seconds"]
    return out


def final_party(segments: list[dict], clear_name: str | None) -> list[list]:
    """[species, level, hp, max_hp] of the party at the end of the clearing segment (or the last tick of the last segment)."""
    pool = [s for s in segments if s["name"] == clear_name] or segments[-1:]
    for s in reversed(pool):
        for r in reversed(s["recs"]):
            if r.get("kind") == "tick" and r.get("party"):
                return r["party"]
    return []


def party_metrics(party: list[list]) -> dict:
    from knowledge import leafgreen_data as lg
    levels = [p[1] for p in party]
    types = set()
    for p in party:
        types.update(lg.POKEMON_TYPES.get(str(p[0]).upper(), ()))
    return {"party": [f"{p[0]} L{p[1]}" for p in party], "avg_level": round(sum(levels) / len(levels), 1) if levels else None,
            "min_level": min(levels, default=None), "max_level": max(levels, default=None), "type_spread": len(types)}


def _git_describe(started: str | None, seconds: float = 0.0) -> str | None:
    """`git describe` of the newest commit before the segment finished (what the harness was when the run played), or None when git or the history is not there."""
    import subprocess
    t = _parse_ts(started)
    if not t:
        return None
    when = datetime.fromtimestamp(t.timestamp() + seconds).strftime("%Y-%m-%d %H:%M:%S")
    try:
        sha = subprocess.run(["git", "rev-list", "-1", f"--before={when}", "HEAD"], cwd=ROOT, capture_output=True, text=True, timeout=20).stdout.strip()
        return subprocess.run(["git", "describe", "--tags", "--always", sha], cwd=ROOT, capture_output=True, text=True, timeout=20).stdout.strip() or None if sha else None
    except (OSError, subprocess.SubprocessError):
        return None


def _usd(tot: Counter, model: str) -> tuple[float, float]:
    """(dollars, the estimated part of them).  Calls that carry a `cost_usd` use it; the rest (everything before pricing existed, 2026-12-09) are billed at the
    published rate for the model at the PEAK price, so an estimate is an upper bound.  A model with no known price costs 0 and says so through an estimated share of 0."""
    from agent import pricing
    rates, _ = pricing.resolve(model)
    est = 0.0
    if rates is not None and tot["llm_calls_priced"] < tot["llm_calls"]:
        unpriced = 1 - tot["llm_calls_priced"] / max(1, tot["llm_calls"])
        est = unpriced * pricing.call_cost(rates, tot["prompt_tokens"], tot["completion_tokens"], tot["cached_tokens"], when=datetime(2026, 1, 5, 13, 0, tzinfo=timezone.utc))
    return round(tot["cost_recorded"] + est, 4), est


def top_refusals(segments: list[dict], n: int = 6) -> list[dict]:
    """What the tools said no to most, across the playthrough: [{text, count, tools}]."""
    groups: dict[str, dict] = {}
    for s in segments:
        for g in analyze_run.refusals(s["recs"], top=10_000)["groups"]:
            if _HANDOFF.match(g["text"]):
                continue
            t = groups.setdefault(g["text"], {"text": g["text"][:140], "count": 0, "tools": Counter()})
            t["count"] += g["count"]
            t["tools"].update(g["tools"])
    rows = sorted(groups.values(), key=lambda g: -g["count"])[:n]
    return [{**g, "tools": dict(g["tools"].most_common(2))} for g in rows]


def playthrough_metrics(manifest: dict, segments: list[dict], battles: list[dict], final_journal: dict) -> dict:
    kept, dead = lineage(segments)
    per_kept = [segment_metrics(s["recs"]) for s in kept]
    per_dead = [segment_metrics(s["recs"]) for s in dead]
    tot: Counter = Counter()
    for m in per_kept:
        tot.update(m)
    dead_tot: Counter = Counter()
    for m in per_dead:
        dead_tot.update(m)
    events = timeline_events(kept)
    clear_name = manifest.get("clear_segment")
    cleared = bool(clear_name) or any("hall_of_fame" in e["text"] for e in events)
    clear_idx = next((i for i, s in enumerate(kept) if s["name"] == clear_name), len(kept) - 1)
    clear_seg = kept[clear_idx] if kept else None
    upto = per_kept[:clear_idx + 1]
    clear_tot: Counter = Counter()
    for m in upto:
        clear_tot.update(m)
    tr_won, tr_lost = clear_tot["trainer_won"], clear_tot["trainer_lost"]
    battles_decisive = clear_tot["trainer_won"] + clear_tot["trainer_lost"] + clear_tot["wild_won"] + clear_tot["wild_lost"]
    tool_calls = max(1, clear_tot["tool_calls"])
    steps = max(1, clear_tot["steps"])
    cost_total, est = _usd(clear_tot, manifest.get("model", ""))
    dead_usd, _ = _usd(dead_tot, manifest.get("model", ""))
    bq = battle_quality(battles)
    party = party_metrics(final_party(kept, clear_name))
    tokens = clear_tot["prompt_tokens"] + clear_tot["completion_tokens"]
    all_tokens = tokens + sum(m["prompt_tokens"] + m["completion_tokens"] for m in per_kept[clear_idx + 1:])
    dead_tokens = dead_tot["prompt_tokens"] + dead_tot["completion_tokens"]
    return {
        "name": manifest["name"], "label": manifest.get("label", manifest["name"]), "model": manifest.get("model"), "cleared": cleared,
        "setup": {"vision": (clear_seg["meta"] if clear_seg else {}).get("use_vision"), "temperature": (clear_seg["meta"] if clear_seg else {}).get("temperature"),
                  "harness": _git_describe((clear_seg["meta"] if clear_seg else {}).get("started"), max((r.get("t", 0) for r in clear_seg["recs"]), default=0) if clear_seg else 0),
                  "started": segments[0]["meta"].get("started") if segments else None},
        "segments": {"total": len(segments), "kept": len(kept), "dead_branches": len(dead), "dead_branch_share": round(len(dead) / len(segments), 3) if segments else 0.0,
                     "to_clear": clear_idx + 1, "first": segments[0]["name"] if segments else None, "clear": clear_name},
        "outcome": {"cleared": cleared, "badges": final_journal.get("badges_earned"), "league_blackouts": clear_tot["league_blackouts"], "journal_league_losses": final_journal.get("league_losses"),
                    "story_beats": len(final_journal.get("milestones") or []), "starter": final_journal.get("starter"),
                    "milestones": [e for e in events if e["kind"] == "milestone"][:25], "badge_timeline": [e for e in events if e["kind"] == "badge"]},
        "effort": {"steps": clear_tot["steps"], "steps_vs_scripted": round(clear_tot["steps"] / SCRIPTED_STEPS, 2), "llm_calls": clear_tot["llm_calls"],
                   "tool_calls": clear_tot["tool_calls"], "wall_hours": round(clear_tot["seconds"] / 3600, 2), "calls_per_step": round(clear_tot["llm_calls"] / steps, 2),
                   "decisive_battles": battles_decisive},
        "cost": {"prompt_tokens": clear_tot["prompt_tokens"], "completion_tokens": clear_tot["completion_tokens"], "total_tokens": tokens,
                 "cache_hit_rate": round(clear_tot["cached_tokens"] / clear_tot["prompt_tokens"], 3) if clear_tot["prompt_tokens"] else 0.0,
                 "usd": cost_total, "usd_estimated_share": round(est / cost_total, 2) if cost_total else 0.0, "usd_per_badge": round(cost_total / 8, 4),
                 "usd_incl_dead_branches": round(cost_total + dead_usd, 2),
                 "tokens_incl_dead_branches": all_tokens + dead_tokens, "dead_branch_tokens": dead_tokens,
                 "dead_branch_token_share": round(dead_tokens / (all_tokens + dead_tokens), 3) if all_tokens + dead_tokens else 0.0},
        "battle": {"trainer_won": tr_won, "trainer_lost": tr_lost, "trainer_win_rate": round(tr_won / (tr_won + tr_lost), 3) if tr_won + tr_lost else None,
                   "wild_won": clear_tot["wild_won"], "wild_fled": clear_tot["wild_fled"], "caught": clear_tot["wild_caught"],
                   "faints": clear_tot["ev:faint"], "faints_per_battle": round(clear_tot["ev:faint"] / battles_decisive, 3) if battles_decisive else None,
                   "blackouts": clear_tot["ev:blackout"],
                   "blackouts_per_100_trainer_battles": round(100 * clear_tot["ev:blackout"] / max(1, tr_won + tr_lost), 2),
                   "revive_and_heal_calls": clear_tot["tool:heal"] + clear_tot["tool:use_item"], **bq},
        "judgement": {"refusals": clear_tot["refusals"], "refusal_share": round(clear_tot["refusals"] / tool_calls, 3),
                      "repeat_calls": clear_tot["repeat_calls"], "repeat_calls_per_100": round(100 * clear_tot["repeat_calls"] / tool_calls, 2),
                      "state_polls": clear_tot["state_polls"], "state_poll_per_100": round(100 * clear_tot["state_polls"] / tool_calls, 1),
                      "empty_rounds": clear_tot["empty_rounds"], "empty_round_share": round(clear_tot["empty_rounds"] / max(1, clear_tot["llm_calls"]), 4),
                      "raw_input_share": round((clear_tot["tool:press_button"] + clear_tot["tool:walk_to"]) / tool_calls, 3),
                      "watchdog_stops": clear_tot["watchdog_stops"], "top_refusals": top_refusals(kept[:clear_idx + 1]),
                      "tool_mix": dict(Counter({k[5:]: v for k, v in clear_tot.items() if k.startswith("tool:")}).most_common(8))},
        "team": {**party, "dex_owned": final_journal.get("dex_owned"), "catches": clear_tot["ev:catch"], "evolutions": clear_tot["ev:evolve"],
                 "level_ups": clear_tot["ev:level_up"], "achievements": final_journal.get("achievements"), "hm_moves_used": clear_tot["ev:hm_use"]},
        "robustness": {"interrupted_segments": sum(m.get("end:interrupted", 0) for m in per_kept), "max_step_segments": sum(m.get("end:max_steps", 0) for m in per_kept),
                       "error_segments": sum(m.get("end:error", 0) for m in per_kept)},
    }


# ── scoring ──────────────────────────────────────────────────────────────────────────────────────

def _scale(value, key: str) -> float | None:
    """0-100 between the anchors (worst -> 0, best -> 100); None when there is no value to score."""
    if value is None:
        return None
    worst, best = ANCHORS[key]
    if key.endswith("_log"):
        value, worst, best = (math.log(max(v, 1e-9)) for v in (value, worst, best))
    x = (value - worst) / (best - worst)
    return round(100 * min(1.0, max(0.0, x)), 1)


def _mean(xs):
    xs = [x for x in xs if x is not None]
    return round(sum(xs) / len(xs), 1) if xs else None


def score(m: dict) -> dict:
    o, b, j, e, c, t = m["outcome"], m["battle"], m["judgement"], m["effort"], m["cost"], m["team"]
    outcome = 100.0 if o["cleared"] else round(60 * (o.get("badges") or 0) / 8, 1)     # the clear is the point; a run that did not clear scores its badges out of 60
    pillars = {
        "outcome": round(outcome, 1),
        "battle": _mean([_scale(b["trainer_win_rate"], "trainer_win_rate"), _scale(b["faints_per_battle"], "faints_per_battle"),
                         _scale(b["blackouts_per_100_trainer_battles"], "blackouts_per_100_trainer_battles"),
                         _scale(o["league_blackouts"], "league_whiteouts"), _scale(b["super_effective_share"], "super_effective_share")]),
        "judgement": _mean([_scale(j["refusal_share"], "refusal_share"), _scale(j["repeat_calls_per_100"], "repeat_calls_per_100"),
                            _scale(j["state_poll_per_100"], "state_poll_per_100"), _scale(j["empty_round_share"], "empty_round_share")]),
        "efficiency": _mean([_scale(e["steps_vs_scripted"], "steps_vs_scripted_log"), _scale(e["llm_calls"], "llm_calls_log")]),
        "cost": _scale(c["total_tokens"], "tokens_to_clear_log"),
        "team": _mean([_scale(t["avg_level"], "avg_party_level"), _scale(t["type_spread"], "type_spread")]),
    }
    have = {k: v for k, v in pillars.items() if v is not None}
    wsum = sum(WEIGHTS[k] for k in have)
    composite = round(sum(WEIGHTS[k] * v for k, v in have.items()) / wsum, 1) if wsum else None
    return {"pillars": pillars, "composite": composite, "weights": WEIGHTS}


# ── rendering ────────────────────────────────────────────────────────────────────────────────────

def _fmt(v, kind=""):
    if v is None:
        return "n/a"
    if kind == "pct":
        return f"{100 * v:.1f}%"
    if kind == "usd":
        return f"${v:,.2f}"
    if kind == "M":
        return f"{v / 1e6:.1f}M"
    if isinstance(v, float):
        return f"{v:,.2f}".rstrip("0").rstrip(".")
    return f"{v:,}" if isinstance(v, int) else str(v)


# (section, label, getter, kind, better): better is "high", "low" or "" (descriptive, not ranked)
ROWS = [
    ("Outcome", "Cleared the game", lambda m: "yes" if m["outcome"]["cleared"] else "no", "", ""),
    ("Outcome", "Badges", lambda m: m["outcome"]["badges"], "", "high"),
    ("Outcome", "Elite Four / Champion whiteouts before the clear", lambda m: m["outcome"]["league_blackouts"], "", "low"),
    ("Outcome", "Story beats recorded (harness-dependent: not ranked)", lambda m: m["outcome"]["story_beats"], "", ""),
    ("Effort", "Decision steps to clear", lambda m: m["effort"]["steps"], "", "low"),
    ("Effort", "Steps vs the scripted chain (1,937)", lambda m: m["effort"]["steps_vs_scripted"], "x", "low"),
    ("Effort", "LLM calls", lambda m: m["effort"]["llm_calls"], "", "low"),
    ("Effort", "Wall-clock hours (endpoint latency included)", lambda m: m["effort"]["wall_hours"], "", ""),
    ("Effort", "LLM calls per step", lambda m: m["effort"]["calls_per_step"], "", ""),
    ("Effort", "Wall-clock seconds per LLM call", lambda m: round(m["effort"]["wall_hours"] * 3600 / max(1, m["effort"]["llm_calls"]), 1), "", ""),
    ("Cost", "Tokens (prompt + completion)", lambda m: m["cost"]["total_tokens"], "M", "low"),
    ("Cost", "Prompt-cache hit rate", lambda m: m["cost"]["cache_hit_rate"], "pct", "high"),
    ("Cost", "Dollars to clear (list price; mostly estimated)", lambda m: m["cost"]["usd"], "usd", "low"),
    ("Cost", "Dollars including dead branches", lambda m: m["cost"]["usd_incl_dead_branches"], "usd", "low"),
    ("Cost", "Dead-branch segments (resumed from an older checkpoint)", lambda m: m["segments"]["dead_branches"], "", ""),
    ("Cost", "Tokens spent on dead branches", lambda m: m["cost"]["dead_branch_tokens"], "M", ""),
    ("Battle", "Trainer win rate (won / (won + lost))", lambda m: m["battle"]["trainer_win_rate"], "pct", "high"),
    ("Battle", "Own faints per decisive battle", lambda m: m["battle"]["faints_per_battle"], "", "low"),
    ("Battle", "Blackouts", lambda m: m["battle"]["blackouts"], "", "low"),
    ("Battle", "Blackouts per 100 trainer battles", lambda m: m["battle"]["blackouts_per_100_trainer_battles"], "", "low"),
    ("Battle", "Super-effective share of damaging moves", lambda m: m["battle"]["super_effective_share"], "pct", "high"),
    ("Battle", "Resisted / immune share of damaging moves", lambda m: m["battle"]["resisted_or_immune_share"], "pct", "low"),
    ("Battle", "Wins that left under 25% HP", lambda m: m["battle"]["close_win_share"], "pct", "low"),
    ("Judgement", "Tool refusals per call", lambda m: m["judgement"]["refusal_share"], "pct", "low"),
    ("Judgement", "Calls inside identical-call loops per 100", lambda m: m["judgement"]["repeat_calls_per_100"], "", "low"),
    ("Judgement", "read_game_state per 100 calls", lambda m: m["judgement"]["state_poll_per_100"], "", "low"),
    ("Judgement", "Empty LLM rounds", lambda m: m["judgement"]["empty_rounds"], "", "low"),
    ("Judgement", "Raw press_button / walk_to share of calls", lambda m: m["judgement"]["raw_input_share"], "pct", "low"),
    ("Team", "Average level of the clearing party", lambda m: m["team"]["avg_level"], "", "high"),
    ("Team", "Distinct types in the clearing party", lambda m: m["team"]["type_spread"], "", "high"),
    ("Team", "Pokédex species owned (end of journal)", lambda m: m["team"]["dex_owned"], "", "high"),
    ("Team", "Catches", lambda m: m["team"]["catches"], "", ""),
    ("Team", "Evolutions", lambda m: m["team"]["evolutions"], "", ""),
]


CAVEATS = [
    "- **Model, harness and vision are not separated.** The playthroughs ran on different harness versions (see Setup: hundreds of commits apart) and gemma saw screenshots while the others ran text-only. A gap is that whole combination, not the model alone. Re-run them on one commit and one setting to isolate the model.",
    "- **One playthrough each.** There is no variance estimate; a 5-point gap on any pillar is inside what a different seed could do. Use the raw rows, not the composite, to decide anything.",
    "- **Steps are not comparable across harness versions** (a step is a decision tick; later skills do more per tick). LLM calls and tokens are the fairer effort measures, which is why the efficiency score uses both.",
    "- **Dollars are list price.** Gemma ran on Ollama Cloud before per-call costs were recorded; its cost and deepseek's pre-2026-12-09 calls are estimated from the token counts at the peak rate, so they are upper bounds. beam has no price in `agent/pricing.py`: its dollars use Ollama's listed rates ($0.125 input, $0.015 cached, $0.40 output per million tokens), set through `PRICE_*` for the run.",
    "- **Dead branches are not scored.** A segment resumed from an older checkpoint throws away its successors; that is an operator / harness event (a crash, a fix, a retry), so it is reported and excluded from the model's score. The deepseek playthrough's lineage is rebuilt from the journals' session counter; gemma predates them and is taken as linear (its 3,575 battle outcomes equal the final journal's `total_battles`); beam is taken as linear too (each of its 7 runs resumed from the one before).",
    "- **League whiteouts** are counted from the run logs (a blackout while the player stands in an Elite Four room). The journal's `league_losses` counter is not used: gemma's reads 42 for 14 whiteouts.",
]


def _cell(m, getter, kind):
    v = getter(m)
    return f"{_fmt(v, kind)}{'×' if kind == 'x' and v is not None else ''}" if kind != "x" else (f"{v}×" if v is not None else "n/a")


def render_markdown(results: list[dict], title: str = "Playthrough comparison") -> str:
    names = [r["label"] for r in results]
    lines = [f"# {title}", "", f"Scores are 0-100 per pillar (anchors in `tools/playthrough_report.py`, definitions in `docs/performance-metrics.md`); the composite is the weighted mean of the pillars `{', '.join(f'{k} {int(100 * w)}%' for k, w in WEIGHTS.items())}`.", ""]
    lines += ["## Scorecard", "", "| Pillar | " + " | ".join(names) + " |", "|---|" + "---:|" * len(names)]
    for k in WEIGHTS:
        lines.append(f"| {k.capitalize()} ({int(100 * WEIGHTS[k])}%) | " + " | ".join(_fmt(r["score"]["pillars"][k]) for r in results) + " |")
    lines.append("| **Composite** | " + " | ".join(f"**{_fmt(r['score']['composite'])}**" for r in results) + " |")
    lines += ["", "## Setup", "", "| | " + " | ".join(names) + " |", "|---|" + "---|" * len(names)]
    lines += [f"| {lab} | " + " | ".join(str(get(r) if get(r) is not None else "n/a") for r in results) + " |" for lab, get in (
        ("Model", lambda r: r["model"]), ("Vision", lambda r: "on" if r["setup"]["vision"] else "off"), ("Temperature", lambda r: r["setup"]["temperature"]),
        ("Harness at the clear (`git describe`)", lambda r: r["setup"]["harness"]), ("Started", lambda r: r["setup"]["started"]),
        ("Segments (kept / dead / total)", lambda r: f"{r['segments']['kept']} / {r['segments']['dead_branches']} / {r['segments']['total']}"))]
    section = None
    for sec, label, getter, kind, better in ROWS:
        if sec != section:
            section = sec
            lines += ["", f"## {sec}", "", "| Metric | " + " | ".join(names) + " |", "|---|" + "---:|" * len(names)]
        cells = [_cell(r, getter, kind) for r in results]
        if better and len(results) == 2:
            a, b = getter(results[0]), getter(results[1])
            if isinstance(a, (int, float)) and isinstance(b, (int, float)) and a != b:
                win = 0 if (a > b) == (better == "high") else 1
                cells[win] = f"**{cells[win]}**"
        lines.append(f"| {label} | " + " | ".join(cells) + " |")
    lines += ["", "## Pace: cumulative LLM calls (and hours) when each badge landed", "", "| Badge | " + " | ".join(names) + " |", "|---|" + "---:|" * len(names)]
    for n in range(1, 9):
        cells = []
        for r in results:
            e = next((x for x in r["outcome"]["badge_timeline"] if f"#{n}" in x["text"]), None)
            cells.append(f"{e['llm_calls']:,} ({e['seconds'] / 3600:.1f} h)" if e else "n/a")
        lines.append(f"| {n} | " + " | ".join(cells) + " |")
    clear = [next((x for x in r["outcome"]["milestones"] if "hall_of_fame" in x["text"]), None) for r in results]
    lines.append("| Clear | " + " | ".join(f"{e['llm_calls']:,} ({e['seconds'] / 3600:.1f} h)" if e else f"{r['effort']['llm_calls']:,} ({r['effort']['wall_hours']:.1f} h)" for e, r in zip(clear, results)) + " |")
    lines += ["", "## What the tools said no to (top refusals)", ""]
    for r in results:
        lines += [f"**{r['label']}**", ""]
        lines += [f"- {g['count']}× `{g['text']}` ({', '.join(f'{k} {v}' for k, v in g['tools'].items())})" for g in r["judgement"]["top_refusals"]] + [""]
    lines += ["## Party at the clear", ""] + [f"- **{r['label']}**: {', '.join(r['team']['party'])}" for r in results]
    lines += ["", "## Reading this comparison", "", *CAVEATS]
    return "\n".join(lines) + "\n"


# ── cli ──────────────────────────────────────────────────────────────────────────────────────────

def _load_battles(manifest: dict, segments: list[dict]) -> list[dict]:
    """The battle-journal lines inside the playthrough's time window (the global log before per-save journals, the last journal's after)."""
    start = _parse_ts(segments[0]["meta"].get("started")) if segments else None
    last = segments[-1] if segments else None
    end = _parse_ts(last["meta"].get("started")) if last else None
    if end and last["recs"]:
        end = end.fromtimestamp(end.timestamp() + max(r.get("t", 0) for r in last["recs"]))
    path = ROOT / manifest["battles"] if manifest.get("battles") else ROOT / "logs" / "battles.jsonl"
    out = []
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                try:
                    b = json.loads(line)
                except ValueError:
                    continue
                ts = _parse_ts(b.get("timestamp"))
                if ts and start and end and start <= ts <= end:
                    out.append(b)
    except OSError:
        pass
    return out


def run(manifests: list[dict], runs_dir: Path = RUNS) -> list[dict]:
    results = []
    for mf in manifests:
        segs = load_segments(mf, runs_dir)
        if not segs:
            raise SystemExit(f"{mf['name']}: no run directories between {mf['first']} and {mf['last']} for model {mf.get('model')}")
        jp = ROOT / mf["journal"] if mf.get("journal") else None
        journal = json.loads(jp.read_text()) if jp and jp.exists() else (segs[-1]["journal"] or {})
        m = playthrough_metrics(mf, segs, _load_battles(mf, segs), journal)
        m["score"] = score(m)
        results.append(m)
    return results


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--manifest", default=str(DEFAULT_MANIFEST))
    ap.add_argument("--json", action="store_true", help="print the numbers instead of the table")
    ap.add_argument("--out", help="also write the markdown table here")
    args = ap.parse_args(argv)
    manifests = json.loads(Path(args.manifest).read_text())["playthroughs"]
    results = run(manifests)
    if args.json:
        print(json.dumps(results, indent=1, default=str))
    else:
        md = render_markdown(results)
        print(md)
        if args.out:
            Path(args.out).write_text(md)
    return 0


if __name__ == "__main__":
    sys.exit(main())
