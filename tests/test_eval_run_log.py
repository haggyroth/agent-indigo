"""An eval scenario keeps the same trace a real run does (run.jsonl + meta.json), so a run that looped or jittered can be read afterwards."""
import json
import types

from evals import runner


class _Result:
    passed = True

    def to_dict(self):
        return {"passed": True, "steps": 3, "reason": "goal"}

    def summary(self):
        return "ok"


def _scenario():
    goal = types.SimpleNamespace(desc="reach somewhere")
    return types.SimpleNamespace(name="demo", goal=goal, max_steps=5, max_wall_s=0, run_mode="hall_of_fame", xfail="", start_state="", start_save="")


def test_run_passes_a_run_log_and_reports_where_it_is(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "EVAL_DIR", tmp_path)
    seen = {}

    def run_episode(rt, **kw):
        seen["log"] = kw["run_log"]
        kw["run_log"].event("tool", name="go_to", args="{}", result="Arrived", map=[3, 0], pos=[1, 1])
        return _Result()
    out = runner._run(_scenario(), object(), types.SimpleNamespace(run_episode=run_episode), False, 1)
    d = tmp_path / "runs"
    (run_dir,) = list(d.iterdir())
    assert run_dir.name.endswith("-demo") and out["run_log"] == str(run_dir)
    rows = [json.loads(line) for line in (run_dir / "run.jsonl").read_text().splitlines()]
    assert rows[0]["kind"] == "tool" and rows[0]["name"] == "go_to"
    meta = json.loads((run_dir / "meta.json").read_text())
    assert meta["scenario"] == "demo" and meta["goal"] == "reach somewhere" and meta["max_steps"] == 5 and "model" in meta


def test_a_second_trial_gets_its_own_directory(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "EVAL_DIR", tmp_path)
    agent = types.SimpleNamespace(run_episode=lambda rt, **kw: _Result())
    runner._run(_scenario(), object(), agent, False, 1)
    runner._run(_scenario(), object(), agent, False, 2)
    names = sorted(p.name for p in (tmp_path / "runs").iterdir())
    assert len(names) == 2 and names[1].endswith("-demo-t2") or names[0].endswith("-demo-t2")
