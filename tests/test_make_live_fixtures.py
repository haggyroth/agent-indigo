"""tools/make_live_fixtures.py (#279): the recipe table and the CLI's no-emulator paths."""
from tools import make_live_fixtures as mk


def test_every_recipe_is_a_function_with_a_description():
    assert set(mk.RECIPES) >= {"threemon", "vermilion", "league_door"}
    assert all(callable(fn) and doc for fn, doc in mk.RECIPES.values())


def test_list_reports_existing_and_missing_fixtures(tmp_path, capsys):
    (tmp_path / "vermilion.ss1").write_bytes(b"x")
    assert mk.main_cli(["--list", "--out", str(tmp_path)]) == 0
    lines = {line.split()[0]: line.split()[1] for line in capsys.readouterr().out.splitlines()}
    assert lines["vermilion"] == "exists" and lines["threemon"] == "missing"


def test_unknown_recipes_and_up_to_date_folders_never_touch_the_emulator(tmp_path, capsys):
    assert mk.main_cli(["--only", "nope", "--out", str(tmp_path)]) == 2
    for name in mk.RECIPES:
        (tmp_path / f"{name}.ss1").write_bytes(b"x")
    assert mk.main_cli(["--out", str(tmp_path)]) == 0 and "nothing to do" in capsys.readouterr().out


def test_the_elite_four_eval_starts_from_a_state_this_tool_can_rebuild():
    """It used to start from the live suite's league_door state, whose weak team quest('elite_four') refuses: the scenario could never pass."""
    from pathlib import Path
    from evals.scenarios import by_name
    assert Path(by_name("elite_four").start_state).stem == "elite_four" and "elite_four" in mk.RECIPES
