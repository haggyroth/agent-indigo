"""SAVE_DIR (where save_state(slot) writes) can be redirected, so a test or eval never touches the developer's saves/ (#466)."""
import importlib
from pathlib import Path

import config


def test_save_dir_defaults_to_the_repo_saves_folder(monkeypatch):
    monkeypatch.delenv("SAVE_DIR", raising=False)
    try:
        assert importlib.reload(config).SAVE_DIR == config.PROJECT_ROOT / "saves"
    finally:
        monkeypatch.undo()
        importlib.reload(config)


def test_save_dir_can_be_overridden(monkeypatch, tmp_path):
    monkeypatch.setenv("SAVE_DIR", str(tmp_path / "slots"))
    try:
        assert importlib.reload(config).SAVE_DIR == Path(tmp_path / "slots")
    finally:
        monkeypatch.undo()
        importlib.reload(config)
