"""Live tests: drive the REAL ROM through the native libmgba binding.

They are skipped automatically when the binding, the ROM, or the fixtures are missing (so CI, which has
no ROM, just skips them). Run locally with:

    python -m pytest tests/live -v

Fixtures live in `saves/live/` (gitignored — ROM-derived). See tests/live/README.md for what each one is.
"""
import hashlib
import os
import shutil
import sys
from pathlib import Path

import pytest

# A live run is headless, text-only and starts from the fixture, whatever the developer's .env says (SHOW_WINDOW=true would open a paced window and make these tests crawl). The `rt` fixture
# applies these for the live session ONLY and undoes them at teardown: nothing is changed at import time, so a combined `pytest` run keeps the developer's settings for the unit tests.
HEADLESS = {"USE_VISION": False, "SHOW_WINDOW": False, "START_FROM_STATE": "", "RESUME": ""}

ROOT = Path(__file__).resolve().parents[2]
LIVE_DIR = Path(os.environ.get("LIVE_DIR", ROOT / "saves" / "live"))
ROM = Path(os.path.expanduser(os.environ.get("ROM_PATH", "~/mgba-http/Pokemon_LeafGreen.gba")))


def _digest(paths) -> dict:
    return {str(p): hashlib.md5(p.read_bytes()).hexdigest() for p in paths}


@pytest.fixture(scope="session", autouse=True)
def _work_sav_is_never_written():
    """No test may write the real work.sav (the cartridge save is file-backed: boot from a copy), nor the developer's own save-state slots (saves/slot_N.ss1: `rt` redirects SAVE_DIR
    to a temp dir, #466). A change fails the session, loudly, so a poisoned fixture or a clobbered slot is caught at once."""
    sav = LIVE_DIR / "work.sav"
    before = hashlib.md5(sav.read_bytes()).hexdigest() if sav.exists() else None
    slots = _digest(sorted((ROOT / "saves").glob("slot_*.ss1")))
    fixtures = _digest(sorted(LIVE_DIR.glob("*.ss1")))
    yield
    now = _digest(p for p in sorted(LIVE_DIR.glob("*.ss1")) if str(p) in fixtures)                    # (a missing fixture a test makes is fine)
    assert now == fixtures, f"the live session rewrote its own fixtures: {sorted(k for k in fixtures if now.get(k) != fixtures[k])}"
    if before is not None:
        assert hashlib.md5(sav.read_bytes()).hexdigest() == before, f"{sav} was modified during the live session: something booted from or loaded it directly instead of from a copy"
    after = _digest(sorted((ROOT / "saves").glob("slot_*.ss1")))
    assert after == slots, f"the live session changed the developer's save-state slots: {sorted(k for k in set(slots) | set(after) if slots.get(k) != after.get(k))}"


@pytest.fixture(scope="session")
def rt(tmp_path_factory):
    """One emulator runtime for the whole live session (booting takes a few seconds)."""
    if not ROM.exists():
        pytest.skip(f"ROM not found at {ROM}")
    sav = LIVE_DIR / "work.sav"
    if not sav.exists():
        pytest.skip(f"fixture {sav} missing — see tests/live/README.md")
    try:
        import game.mgba_core as mgba_core   # needs the compiled cffi binding
    except Exception as e:      # ImportError / OSError when libmgba isn't built
        pytest.skip(f"native binding unavailable: {e}")
    sys.path.insert(0, str(ROOT))
    import config   # read the developer's .env NOW, so the undo below puts their values back
    import main
    import knowledge.system_prompt as system_prompt
    tmp = tmp_path_factory.mktemp("live")
    # Boot from a COPY: the runtime's cartridge save is file-backed, so an in-game save (the Cable Club asks "Would you like to save?" before every link-up) would otherwise overwrite the
    # fixture and every later test would boot from it.
    boot_sav = tmp / "work.sav"
    shutil.copyfile(sav, boot_sav)
    (tmp / "saves").mkdir()
    mp = pytest.MonkeyPatch()
    # Everything below is restored at teardown: it must not leak into whatever runs after the live session (the unit tests of a combined run, a later `importlib.reload(config)`).
    for module in (config, main, mgba_core, system_prompt):     # `from config import X` copied the values, so each consumer is patched, not just config
        for name, value in HEADLESS.items():
            if hasattr(module, name):
                mp.setattr(module, name, value)
    for name, value in HEADLESS.items():                        # the subprocesses (fixture builders, the link partner) and any reload of config read the environment
        if isinstance(value, bool):
            mp.setenv(name, str(value).lower())
        else:
            mp.delenv(name, raising=False)
    # save_state(slot) (challenge_leader, the League, the first look at a foe …) writes SAVE_DIR/slot_N.ss1: keep that off the developer's own saves/ (#466).
    mp.setattr(mgba_core, "SAVE_DIR", tmp / "saves")
    mp.setenv("START_FROM_SAVE", str(boot_sav))
    try:
        runtime = main.build_runtime(start_save=str(boot_sav), start_state="", ltm_path=str(tmp / "ltm.json"), journal_path=str(tmp / "j.jsonl"),
                                     verbose=False)
    except main.StartPointError as e:
        mp.undo()
        pytest.skip(f"start point could not be loaded: {e}")
    if runtime is None:
        mp.undo()
        pytest.skip("emulator runtime could not be built")
    yield runtime
    mp.undo()


@pytest.fixture
def live(rt):
    """Per-test handle: `live.load('threemon')` restores a fixture state; helpers from harness.py."""
    from live.harness import Live
    return Live(rt, LIVE_DIR)
