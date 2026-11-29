"""The live session is headless and text-only whatever the developer's environment says — and only for the session (#476)."""
import os


def test_the_live_session_is_headless_text_only_and_starts_from_the_fixture(rt):
    import config
    import game.mgba_core as mgba_core
    import knowledge.system_prompt as system_prompt
    import main
    assert (config.USE_VISION, main.USE_VISION, system_prompt.USE_VISION) == (False, False, False)
    assert (config.SHOW_WINDOW, mgba_core.SHOW_WINDOW) == (False, False)
    assert (config.RESUME, main.RESUME, config.START_FROM_STATE, main.START_FROM_STATE) == ("", "", "", "")
    assert main._resume_state() == ""                                   # a developer's RESUME=latest must not send the live session to a checkpoint
    assert (os.environ["USE_VISION"], os.environ["SHOW_WINDOW"]) == ("false", "false")      # what the fixture-building subprocesses inherit
    assert "RESUME" not in os.environ and "START_FROM_STATE" not in os.environ
