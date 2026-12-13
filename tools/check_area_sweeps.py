"""Run quest('sweep <area>') over pre-League areas on the real game and report what is left (no model, no cost).

    python tools/check_area_sweeps.py                       # every pre-League area (about half an hour)
    python tools/check_area_sweeps.py "Silph Co." "Routes 19-21"
    python tools/check_area_sweeps.py --verbose "Victory Road"

Needs the ROM, the compiled binding and saves/live/ (work.sav and league_door). One area at a time; run several copies for a shorter wall-clock time.
Staging is tests/live/sweep_stage.py: a L70 team, open roads, and every foe at 1 HP."""
import argparse
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "tools"))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("areas", nargs="*", help="area names (default: every pre-League area)")
    parser.add_argument("--live-dir", default=str(ROOT / "saves" / "live"))
    parser.add_argument("--verbose", action="store_true", help="print every call's answer")
    args = parser.parse_args()
    for key, value in (("PYTHON_DOTENV_DISABLED", "1"), ("SHOW_WINDOW", "false"), ("USE_VISION", "false"), ("LOG_LEVEL", "quiet")):
        os.environ.setdefault(key, value)

    import game.mgba_core as mgba_core
    import make_live_fixtures
    from live import sweep_stage

    live_dir = Path(args.live_dir)
    live, tmp = make_live_fixtures.build_live(live_dir, live_dir / "work.sav")
    mgba_core.SAVE_DIR = tmp
    failed = []
    for area in args.areas or list(sweep_stage.STARTS):
        started = time.time()
        sweep_stage.stage(live, area)
        trainers, items, out = sweep_stage.clear(live, area, say=(lambda line: print(line, flush=True)) if args.verbose else None)
        ok = not trainers and not items
        print(f"{'OK  ' if ok else 'LEFT'} {area}  ({time.time() - started:.0f}s)", flush=True)
        if not ok:
            failed.append(area)
            print(f"     trainers {trainers}\n     items {items}\n     last: {out[:600]}", flush=True)
    print(f"{len(failed)} area(s) not cleared" + (": " + ", ".join(failed) if failed else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
