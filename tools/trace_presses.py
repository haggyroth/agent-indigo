#!/usr/bin/env python3
"""Run ONE tool from a saved emulator state and show what every button press of its driver did (game/press_trace.py) — the audit tool for button-press waste.

    python tools/trace_presses.py --fixture vermilion --tool shop
    python tools/trace_presses.py --state saves/live/post_surge.ss1 --tool save_game --timeline
    python tools/trace_presses.py --fixture route8 --tool go_to --args '{"destination": "Lavender Town"}' --json out.json

--fixture NAME is saves/live/NAME.ss1 (the live-suite fixtures); --state PATH is any .ss1. The state is traced as it is: this tool never writes game memory (the write guard allows no such site outside the
live-suite harness — to trace a heal, trace from a state whose party is hurt, or stage it in a live test as tests/live/test_press_budgets_live.py does). The model is never involved: the tool's
deterministic driver runs on the real ROM. Reads memory passively — see the module docstring for why that matters. The output is the press and frame totals by class and by button, the longest run
of bumps, and with --timeline the compressed press-by-press story.

A press-budget regression guard for the drivers that were fixed lives in tests/live/test_press_budgets_live.py.
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    where = ap.add_mutually_exclusive_group(required=True)
    where.add_argument("--fixture", help="a live-suite fixture name (saves/live/NAME.ss1)")
    where.add_argument("--state", help="path to an emulator state (.ss1)")
    ap.add_argument("--tool", required=True, help="the tool to run (shop, heal, go_to, save_game, ...)")
    ap.add_argument("--args", default="{}", help="the tool's arguments as JSON (default {})")
    ap.add_argument("--timeline", action="store_true", help="print the compressed press-by-press timeline")
    ap.add_argument("--json", help="write every press as JSON to this path")
    args = ap.parse_args(argv)

    state = Path(args.state).expanduser() if args.state else ROOT / "saves" / "live" / f"{args.fixture}.ss1"
    if not state.is_file():
        print(f"no such state: {state}", file=sys.stderr)
        return 2
    json.loads(args.args)                                   # fail early on bad JSON

    import main as agent_main
    from game.press_trace import PressTracer, longest_run, rle, summarize, wasted
    with tempfile.TemporaryDirectory(prefix="trace-presses-") as tmp:
        rt = agent_main.build_runtime(start_state=str(state), ltm_path=f"{tmp}/ltm.json", journal_path=f"{tmp}/j.jsonl", verbose=False)
        if rt is None:
            print("could not build the emulator runtime (is the ROM at ROM_PATH and the binding built?)", file=sys.stderr)
            return 2
        c, r, m = rt.client, rt.reader, rt.mgba
        m.tick(30)
        start = (tuple(r.read_current_map()), tuple(r.read_player_pos()))
        with PressTracer(m, r) as t:
            t.label = args.tool
            result = c._execute(args.tool, args.args)
        end = (tuple(r.read_current_map()), tuple(r.read_player_pos()))
        s = summarize(t.rows)
        print(f"{args.tool} {args.args} from {state.name}: map/pos {start} -> {end}")
        print(f"presses {s['presses']}  frames {s['frames']}  wasted {wasted(t.rows)} (bump / dropped key)  longest bump run {longest_run(t.rows)}  idle waits {t.idle_waits}")
        print(f"by class  {s['classes']}\nby button {s['buttons']}")
        print(f"result: {str(result)[:300]}")
        if args.timeline:
            print("\n".join(rle(t.rows)))
        if args.json:
            t.dump(args.json)
    return 0


if __name__ == "__main__":
    sys.exit(main())
