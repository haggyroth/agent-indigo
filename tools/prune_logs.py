#!/usr/bin/env python3
"""Free disk from old run directories: delete the checkpoints (emulator states, journal snapshots) and failure shots of every run but the newest N (#481).

    python -m tools.prune_logs                 # what WOULD be deleted (dry run), keeping the newest 10 runs per folder
    python -m tools.prune_logs --keep 5 --yes  # delete

Covers logs/runs and logs/scripted. A run's own trace (run.jsonl, meta.json) is always kept: it is small and tools.analyze_run reads it. The newest N runs are untouched, so a
`RESUME=latest` still finds its checkpoint."""
import argparse
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FOLDERS = ("runs", "scripted")
PRUNABLE = ("checkpoints", "shots", "stalls")          # per-run subfolders that hold the bulk (states, screenshots)


def _size(path: Path) -> int:
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file()) if path.is_dir() else 0


def plan(logs: Path, keep: int) -> list[tuple[Path, int]]:
    """[(directory to delete, bytes)] for every run older than the newest `keep` in logs/runs and logs/scripted."""
    out = []
    for folder in FOLDERS:
        runs = sorted((d for d in (logs / folder).glob("*") if d.is_dir()), key=lambda d: d.name, reverse=True)
        for run in runs[max(keep, 0):]:
            out += [(run / sub, _size(run / sub)) for sub in PRUNABLE if (run / sub).is_dir()]
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--keep", type=int, default=10, help="runs per folder to leave untouched (default 10)")
    ap.add_argument("--yes", action="store_true", help="really delete (default: only list)")
    ap.add_argument("--logs", default=str(ROOT / "logs"), help="the logs folder (default: ./logs)")
    args = ap.parse_args(argv)
    todo = plan(Path(args.logs), args.keep)
    total = sum(n for _, n in todo)
    for path, n in todo:
        print(f"{'delete' if args.yes else 'would delete'}  {n / 1e6:7.1f} MB  {path}")
        if args.yes:
            shutil.rmtree(path)
    print(f"{len(todo)} folder(s), {total / 1e6:.1f} MB {'freed' if args.yes else '(dry run: pass --yes to delete)'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
