"""An eval's save_state slots go to its scratch folder, never over the developer's saves/slot_N.ss1."""
from pathlib import Path

import pytest

from evals import runner

mgba_core = pytest.importorskip("game.mgba_core", exc_type=ImportError)   # needs the compiled binding (skipped in the dependency-light CI job)


def test_slots_are_redirected_for_the_scenario_and_restored(tmp_path):
    before = mgba_core.SAVE_DIR
    with runner._slots_in(tmp_path / "slots"):
        assert mgba_core.SAVE_DIR == Path(tmp_path / "slots")
        assert Path(mgba_core.NativeMGBAClient._slot_path(None, 5)).parent == tmp_path / "slots"
    assert mgba_core.SAVE_DIR == before
