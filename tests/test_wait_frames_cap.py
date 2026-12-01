"""wait_frames says when it clamped the request (a watched run asked for 300 and read 'Waited 120' as if it had waited 300)."""
import types

import pytest

pytest.importorskip("openai")
from agent.lm_studio_client import AgentClient  # noqa: E402


def _client():
    ticked = []
    c = AgentClient.__new__(AgentClient)
    c.mgba = types.SimpleNamespace(tick=ticked.append)
    c.reader = types.SimpleNamespace()
    c._grind_run = None
    return c, ticked


def test_a_request_over_the_cap_is_clamped_and_says_so():
    c, ticked = _client()
    out = c._execute_inner("wait_frames", '{"frames": 300}')
    assert ticked == [120] and out.startswith("Waited 120 frames.") and "you asked for 300" in out


def test_a_request_within_the_cap_is_plain():
    c, ticked = _client()
    assert c._execute_inner("wait_frames", '{"frames": 60}') == "Waited 60 frames." and ticked == [60]


def test_a_transition_tells_the_model_to_advance_dialog_not_to_poll():
    from agent.observation import _loop_signals
    stm = types.SimpleNamespace(visit_count=lambda x, y: 0, stuck=False)
    t = types.SimpleNamespace(reader=types.SimpleNamespace(), diff=types.SimpleNamespace(notes=[]), stm=stm, overworld=False,
                              state=types.SimpleNamespace(context=types.SimpleNamespace(name="TRANSITIONING"), player_x=0, player_y=0))
    out = _loop_signals(t)
    assert any(line.startswith("TRANSITIONING:") and "advance_dialog()" in line for line in out)
    t.state.context.name = "OVERWORLD"
    assert not any(line.startswith("TRANSITIONING:") for line in _loop_signals(t))
