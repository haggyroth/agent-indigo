"""tools/prune_logs frees the bulk of old runs and never touches the newest ones or a run's trace (#481)."""
from tools import prune_logs


def _run(logs, folder, name, with_bulk=True):
    d = logs / folder / name
    d.mkdir(parents=True)
    (d / "run.jsonl").write_text("{}\n")
    (d / "meta.json").write_text("{}")
    if with_bulk:
        (d / "checkpoints").mkdir()
        (d / "checkpoints" / "ckpt.ss1").write_bytes(b"x" * 1000)
        (d / "shots").mkdir()
        (d / "shots" / "a.png").write_bytes(b"y" * 10)
    return d


def test_only_runs_older_than_the_newest_n_are_planned(tmp_path):
    for n in ("20261101-000000", "20261102-000000", "20261103-000000"):
        _run(tmp_path, "runs", n)
    plan = prune_logs.plan(tmp_path, keep=2)
    assert sorted(p.parent.name for p, _ in plan) == ["20261101-000000", "20261101-000000"]
    assert sorted((p.name, n) for p, n in plan) == [("checkpoints", 1000), ("shots", 10)]


def test_both_folders_are_covered_and_keep_is_per_folder(tmp_path):
    for n in ("20261101-000000", "20261102-000000"):
        _run(tmp_path, "runs", n)
        _run(tmp_path, "scripted", n)
    assert len(prune_logs.plan(tmp_path, keep=1)) == 4              # the older run of each folder: checkpoints + shots


def test_a_dry_run_deletes_nothing_and_yes_deletes_only_the_bulk(tmp_path, capsys):
    old = _run(tmp_path, "runs", "20261101-000000")
    _run(tmp_path, "runs", "20261102-000000")
    assert prune_logs.main(["--logs", str(tmp_path), "--keep", "1"]) == 0
    assert (old / "checkpoints").exists() and "dry run" in capsys.readouterr().out
    assert prune_logs.main(["--logs", str(tmp_path), "--keep", "1", "--yes"]) == 0
    assert not (old / "checkpoints").exists() and not (old / "shots").exists()
    assert (old / "run.jsonl").exists() and (old / "meta.json").exists()            # the trace stays
    assert (tmp_path / "runs" / "20261102-000000" / "checkpoints" / "ckpt.ss1").exists()      # the newest run is untouched


def test_a_missing_logs_folder_is_not_an_error(tmp_path):
    assert prune_logs.plan(tmp_path / "nope", keep=3) == []
