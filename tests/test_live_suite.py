"""The live-suite gate must not vouch for code it did not test (#470)."""
import re
from pathlib import Path

import pytest

from tools import live_suite as ls

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize("path", [
    "agent/budgets.py", "agent/events.py", "agent/history.py", "agent/tool_args.py", "agent/llm_retry.py", "config.py", "memory/long_term.py", "memory/journals.py",
    "knowledge/battle.py", "knowledge/system_prompt.py", "knowledge/map_dims.py", "game/link.py", "main.py", "requirements.txt",
    "tests/live/test_fame_live.py", "tests/live/conftest.py", "tools/make_live_fixtures.py", "tools/scripted_run.py", "agent/a_module_nobody_listed_yet.py",
])
def test_runtime_code_is_guarded(path):
    assert ls.guarded([path]) == [path]


@pytest.mark.parametrize("path", [
    "docs/testing.md", "README.md", "CHANGELOG.md", "LICENSE", ".gitignore", ".github/workflows/ci.yml", "pyproject.toml", "requirements-test.txt",
    "tests/test_boot_save.py", "tests/conftest.py", "tests/live/durations.json", "tools/live_suite.py", "tools/gen_tutors.py",
])
def test_paths_that_cannot_change_a_live_test_are_exempt(path):
    assert ls.guarded([path]) == []


def test_every_runtime_module_is_guarded():
    mods = [str(p.relative_to(ROOT)) for d in ("agent", "game", "memory", "knowledge", "evals") for p in (ROOT / d).rglob("*.py")] + ["main.py", "config.py"]
    assert len(mods) > 100
    assert [m for m in mods if not ls.guarded([m])] == []


def test_fixtures_are_collected_from_every_live_test_file():
    wanted = set()
    for f in (ROOT / "tests" / "live").glob("*.py"):
        wanted |= set(re.findall(r'live\.load\("([a-z_0-9]+)"\)', f.read_text()))
    assert set(ls.required_fixtures()) == wanted


def test_a_dirty_tree_is_reported(monkeypatch):
    class R:
        stdout = " M agent/skills/nav.py\n?? new_module.py\n"
    monkeypatch.setattr(ls.subprocess, "run", lambda *a, **k: R)
    assert ls.dirty_files() == ["agent/skills/nav.py", "new_module.py"]


def test_post_status_is_refused_on_a_dirty_tree(monkeypatch, capsys):
    monkeypatch.setattr(ls, "dirty_files", lambda: ["agent/skills/nav.py"])
    monkeypatch.setattr(ls, "post_status", lambda *a: pytest.fail("posted a status for a dirty tree"))
    assert ls.main(["--changed", "origin/main", "--post-status"]) == 2
    assert "uncommitted" in capsys.readouterr().out


def test_a_run_with_a_skip_or_a_failure_is_not_attestable():
    ok = {"passed": 224, "failed": 0, "skipped": 0}
    assert ls.attestable(ok, 0)
    assert not ls.attestable({**ok, "skipped": 1}, 0)           # a skipped test did not run (missing fixture / ROM / binding)
    assert not ls.attestable({**ok, "failed": 1}, 1)
    assert not ls.attestable({"passed": 0, "failed": 0, "skipped": 0}, 0)
    assert not ls.attestable(ok, 3)


def test_summarize_keeps_the_skip_reason(tmp_path):
    xml = tmp_path / "live.xml"
    xml.write_text('<testsuite><testcase classname="tests.live.test_x" name="test_a"><skipped message="fixture saves/live/foo.ss1 missing"/></testcase>'
                   '<testcase classname="tests.live.test_x" name="test_b"/></testsuite>')
    res = ls.summarize(xml)
    assert res["passed"] == 1 and res["skipped"] == 1
    assert "fixture saves/live/foo.ss1 missing" in res["skips"][0]


def _weights():
    import json
    return json.loads((ROOT / "tests" / "live" / "durations.json").read_text())


def test_shards_cover_every_test_exactly_once_in_collection_order():
    tests = [f"tests/live/test_x.py::t{i}" for i in range(23)]
    weights = {t: (i % 5) + 0.1 for i, t in enumerate(tests)}
    groups = ls.shard(tests, weights, 4)
    assert len(groups) == 4
    assert sorted(t for g in groups for t in g) == sorted(tests)
    for g in groups:
        assert g == sorted(g, key=tests.index)


def test_shards_balance_by_weight_not_by_count():
    w = {"a": 100, "b": 30, "c": 30, "d": 30, "e": 10}
    totals = sorted(sum(w[t] for t in g) for g in ls.shard(list(w), w, 2))
    assert totals == [100, 100]          # the heavy test alone against the other four


def test_more_jobs_than_tests_makes_no_empty_shard():
    assert ls.shard(["a", "b"], {}, 6) == [["a"], ["b"]]


def test_an_unweighed_test_still_lands_somewhere():
    groups = ls.shard(["a", "new"], {"a": 50}, 2)
    assert sorted(t for g in groups for t in g) == ["a", "new"]


def test_recorded_durations_only_name_real_live_tests():
    tests = set(ls.collect_tests())
    if not tests:
        pytest.skip("live tests cannot be collected here")
    assert set(_weights()) <= tests, "tests/live/durations.json names a test that no longer exists: regenerate it (docs/testing.md)"
