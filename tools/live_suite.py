"""One-command local run of the live (real-ROM) suite, with a summary and an optional GitHub commit status (#279).

    python tools/live_suite.py                         # run everything, print a summary
    python tools/live_suite.py -k articuno             # a subset (pytest -k)
    python tools/live_suite.py --jobs 6                # six pytest processes, each with its own emulator (default: min(6, cores - 2); 1 = one process)
    python tools/live_suite.py --changed origin/main   # run only if the diff touches guarded code (else exit 0, "not needed")
    python tools/live_suite.py --changed origin/main --post-status   # ...and publish the `live-suite` commit status for HEAD
    python tools/live_suite.py --guard-needed origin/main            # no emulator needed: prints yes/no (what the CI gate runs)

Why a script instead of a CI job: the live tests drive the real ROM through the in-process libmgba binding, and the ROM (plus the ROM-derived fixtures in saves/live) can never be in CI.
So the suite runs on a developer machine and *attests* to the result with a commit status named `live-suite`; .github/workflows/live-gate.yml keeps that status `pending` on pull
requests that touch GUARDED code until a local run flips it. See docs/live-ci.md for the options considered (self-hosted runner, decomp-built ROM) and the recommendation.
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONTEXT = "live-suite"
# What a diff may touch WITHOUT needing the live suite. Everything else is guarded (#470): the old allow-list of ~12 globs over a package of 100+ modules let a PR that touched only
# agent/budgets.py, agent/events.py, config.py, memory/* or knowledge/battle.py publish `live-suite = success ("not needed")`. A new module is therefore guarded by default.
# (fnmatch's `*` also matches `/`.) Generators are exempt because their OUTPUT (knowledge/*) is guarded when it is regenerated.
EXEMPT = (
    "docs/*", "*.md", "LICENSE", ".gitignore", ".env.example", ".github/*", ".claude/*",
    "pyproject.toml", "requirements-test.txt",
    "tests/test_*.py", "tests/conftest.py", "tests/live/durations.json",
    "tools/live_suite.py", "tools/gen_*.py", "tools/analyze_run.py", "tools/trace_presses.py", "tools/bench_reads.py", "tools/prune_logs.py", "tools/ra_sync.py", "tools/reset_journal.py",
)


DURATIONS = ROOT / "tests" / "live" / "durations.json"    # seconds per test (node id) from a reference run; only used to balance the shards. A test missing from it weighs DEFAULT_WEIGHT.
DEFAULT_WEIGHT = 0.3


def collect_tests(keyword: str = "") -> list[str]:
    """Every live test's node id, in collection order (`pytest --collect-only`; it imports the test modules but boots no emulator)."""
    cmd = [sys.executable, "-m", "pytest", "tests/live", "--collect-only", "-q", "-p", "no:cacheprovider", "-o", "addopts="] + (["-k", keyword] if keyword else [])
    out = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True).stdout
    return [line.strip() for line in out.splitlines() if line.startswith("tests/") and "::" in line]


def shard(tests: list[str], weights: dict[str, float], jobs: int) -> list[list[str]]:
    """Split the tests into at most `jobs` groups of about equal total weight (heaviest first onto the lightest group); each group keeps the collection order. The tests are independent
    (each loads its own fixture state and nothing but the emulator is shared), so a file may be split across groups."""
    groups: list[tuple[float, list[str]]] = [(0.0, []) for _ in range(max(1, min(jobs, len(tests))))]
    for t in sorted(tests, key=lambda t: (-weights.get(t, DEFAULT_WEIGHT), t)):
        i = min(range(len(groups)), key=lambda k: groups[k][0])
        groups[i] = (groups[i][0] + weights.get(t, DEFAULT_WEIGHT), groups[i][1] + [t])
    order = {t: i for i, t in enumerate(tests)}
    return [sorted(g, key=order.__getitem__) for _, g in groups if g]


def default_jobs() -> int:
    return max(1, min(6, (os.cpu_count() or 2) - 2))


def changed_files(base: str, refresh: bool = False) -> list[str]:
    """Files changed on HEAD since it left `base`. `refresh` first fetches the remote branch (`origin/main` is only as new as the last fetch: a stale one hides what main gained)."""
    if refresh and base.startswith("origin/"):
        subprocess.run(["git", "fetch", "-q", "origin", base.split("/", 1)[1]], cwd=ROOT, capture_output=True)      # best effort: offline keeps the last fetch
    out = subprocess.run(["git", "diff", "--name-only", f"{base}...HEAD"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    return [line.strip() for line in out.splitlines() if line.strip()]


def guarded(paths) -> list[str]:
    """The changed paths that need the live suite: all of them except the EXEMPT ones."""
    return [p for p in paths if not any(fnmatch.fnmatch(p, g) for g in EXEMPT)]


def dirty_files() -> list[str]:
    """Uncommitted changes (tracked edits and untracked, non-ignored files). The suite runs the WORKING TREE but the status attests a COMMIT, so a dirty tree cannot be attested."""
    out = subprocess.run(["git", "status", "--porcelain"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    return [line[3:] for line in out.splitlines() if line.strip()]


def required_fixtures() -> list[str]:
    """Fixture names every live test file loads (`live.load("name")`), plus work.sav which the runtime boots from. (It used to read test_live_regressions.py only: a missing fixture of any
    other file made `Live.load` skip and the run still attested.)"""
    names = set()
    for f in sorted((ROOT / "tests" / "live").glob("*.py")):
        names |= {m.group(1) for m in re.finditer(r'live\.load\("([a-z_0-9]+)"\)', f.read_text())}
    return sorted(names)


def preflight() -> list[str]:
    """Problems that would make every live test skip (so a green run would mean nothing). Empty = ready."""
    problems = []
    rom = Path(os.path.expanduser(os.environ.get("ROM_PATH", "~/mgba-http/Pokemon_LeafGreen.gba")))
    if not rom.exists():
        problems.append(f"ROM not found at {rom} (set ROM_PATH)")
    live_dir = Path(os.environ.get("LIVE_DIR", ROOT / "saves" / "live"))
    if not (live_dir / "work.sav").exists():
        problems.append(f"{live_dir / 'work.sav'} missing (the battery save the runtime boots from)")
    missing = [f for f in required_fixtures() if not (live_dir / f"{f}.ss1").exists()]
    if missing:
        problems.append("fixtures missing in " + str(live_dir) + ": " + ", ".join(missing) + " — see tests/live/README.md")
    sys.path.insert(0, str(ROOT))
    try:
        import game.mgba_core  # noqa: F401
    except Exception as e:
        problems.append(f"native binding unavailable ({e}) — python -m game._mgba_build")
    return problems


def summarize(junit_xml: Path) -> dict:
    root = ET.parse(junit_xml).getroot()
    suites = [root] if root.tag == "testsuite" else list(root)
    res = {"passed": 0, "failed": 0, "skipped": 0, "seconds": 0.0, "failures": [], "skips": []}
    for suite in suites:
        for case in suite.iter("testcase"):
            res["seconds"] += float(case.get("time") or 0)
            name = f"{case.get('classname', '').split('.')[-1]}::{case.get('name')}"
            if case.find("failure") is not None or case.find("error") is not None:
                res["failed"] += 1
                res["failures"].append(name)
            elif (skipped := case.find("skipped")) is not None:
                res["skipped"] += 1
                res["skips"].append(f"{name}: {(skipped.get('message') or '').strip()[:120]}")
            else:
                res["passed"] += 1
    return res


def attestable(res: dict, code: int) -> bool:
    """A run may be attested only if the whole suite ran and was green: no failure, no skip (a skip is a test that did not run), and something passed."""
    return code == 0 and not res["failed"] and not res["skipped"] and res["passed"] > 0


def head_sha() -> str:
    return subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()


def post_status(sha: str, state: str, description: str) -> None:
    """Publish the `live-suite` commit status with gh (needs `gh auth login` and write access to the repo)."""
    repo = subprocess.run(["gh", "repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
    subprocess.run(["gh", "api", f"repos/{repo}/statuses/{sha}", "-f", f"state={state}", "-f", f"context={CONTEXT}", "-f", f"description={description[:140]}"],
                   cwd=ROOT, check=True, capture_output=True)
    print(f"posted {CONTEXT}={state} on {sha[:8]}: {description}")


def merge(parts: list[dict]) -> dict:
    out = {"passed": 0, "failed": 0, "skipped": 0, "seconds": 0.0, "failures": [], "skips": []}
    for r in parts:
        for k in ("passed", "failed", "skipped", "seconds"):
            out[k] += r[k]
        out["failures"] += r["failures"]
        out["skips"] += r["skips"]
    return out


def run_shards(tmp: Path, keyword: str, jobs: int) -> tuple[dict, int]:
    """Run tests/live as `jobs` pytest processes in parallel and return (merged summary, worst exit code). Each process builds its own runtime (its own emulator, temp save dir and journal,
    see tests/live/conftest.py), so they share nothing but the read-only ROM and fixtures. A shard that dies without writing its report counts as a failure."""
    weights = json.loads(DURATIONS.read_text()) if DURATIONS.exists() else {}
    tests = collect_tests(keyword)
    if not tests:
        return {"passed": 0, "failed": 1, "skipped": 0, "seconds": 0.0, "failures": ["no live test was collected"], "skips": []}, 1
    groups = shard(tests, weights, jobs)
    procs = []
    for i, files in enumerate(groups):
        xml, log = tmp / f"live{i}.xml", tmp / f"live{i}.log"
        cmd = [sys.executable, "-m", "pytest", *files, "-q", "-p", "no:cacheprovider", f"--junitxml={xml}"]
        print(f"shard {i + 1}/{len(groups)}: {len(files)} tests" + (f"  ({' '.join(cmd)})" if len(groups) == 1 else ""), flush=True)
        procs.append((i, files, xml, log, subprocess.Popen(cmd, cwd=ROOT, stdout=open(log, "w"), stderr=subprocess.STDOUT)))
    parts, code = [], 0
    pending = list(procs)
    while pending:
        for item in list(pending):
            i, files, xml, log, proc = item
            if proc.poll() is None:
                continue
            pending.remove(item)
            part = summarize(xml) if xml.exists() else {"passed": 0, "failed": 1, "skipped": 0, "seconds": 0.0, "failures": [f"shard {i + 1} produced no report"], "skips": []}
            parts.append(part)
            rc = 0 if proc.returncode == 5 else proc.returncode or 0      # 5 = nothing collected
            code = max(code, rc)
            print(f"shard {i + 1} done: {part['passed']} passed, {part['failed']} failed, {part['skipped']} skipped", flush=True)
            if part["failed"] or rc:
                print("".join(log.read_text().splitlines(keepends=True)[-60:]), flush=True)
        time.sleep(2)
    return merge(parts), code


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("-k", dest="keyword", default="", help="pytest -k expression")
    ap.add_argument("--jobs", type=int, default=default_jobs(), help="pytest processes to run side by side, each with its own emulator (default %(default)s)")
    ap.add_argument("--changed", metavar="BASE", help="run only if `git diff BASE...HEAD` touches guarded code")
    ap.add_argument("--guard-needed", metavar="BASE", help="print yes/no (does the diff touch guarded code?) and exit; needs no ROM")
    ap.add_argument("--post-status", action="store_true", help=f"publish the `{CONTEXT}` commit status for HEAD (success / failure)")
    args = ap.parse_args(argv)
    if args.post_status and args.keyword:
        print("refusing --post-status with -k: the status attests the WHOLE suite, not a subset.")
        return 2
    if args.post_status and (dirty := dirty_files()):
        print("refusing --post-status with uncommitted changes: the suite would run the working tree but the status would attest the commit.\n  " + "\n  ".join(dirty[:10]))
        return 2

    if args.guard_needed:
        hit = guarded(changed_files(args.guard_needed))
        print("yes" if hit else "no")
        if hit:
            print("guarded files:", ", ".join(hit[:10]) + (" …" if len(hit) > 10 else ""), file=sys.stderr)
        return 0
    if args.changed:
        hit = guarded(changed_files(args.changed, refresh=True))
        if not hit:
            print(f"live suite not needed: no guarded files changed vs {args.changed}")
            if args.post_status:
                post_status(head_sha(), "success", "not needed: no guarded code changed")
            return 0
        print(f"guarded files changed ({len(hit)}): " + ", ".join(hit[:8]) + (" …" if len(hit) > 8 else ""))

    problems = preflight()
    if problems:
        print("The live suite cannot run here:\n  - " + "\n  - ".join(problems))
        return 2

    started = time.time()
    with tempfile.TemporaryDirectory() as tmp:
        res, code = run_shards(Path(tmp), args.keyword, max(1, args.jobs))
    wall = time.time() - started

    total = res["passed"] + res["failed"] + res["skipped"]
    line = f"{res['passed']} passed, {res['failed']} failed, {res['skipped']} skipped of {total} in {wall / 60:.1f} min"
    print("\n" + line)
    if res["failures"]:
        print("FAILED:\n  " + "\n  ".join(res["failures"]))
    if res["skipped"] == total and total:
        print("everything skipped — a green run here would mean nothing (ROM/fixtures/binding?).")
        code = code or 3
    elif res["skipped"]:
        # A skip means some test did NOT run (a missing fixture, ROM or binding): the run cannot vouch for the whole suite, so it is never attested.
        print("SKIPPED (a run with skips is not attested):\n  " + "\n  ".join(res["skips"]))
    if args.post_status:
        post_status(head_sha(), "success" if attestable(res, code) else "failure", line)
    print(json.dumps({k: res[k] for k in ("passed", "failed", "skipped")}))
    return 0 if code == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
