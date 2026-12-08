"""quest('victory_road') says it Reached the Plateau only when the player is on its side — the Plateau FLAG (set by any earlier visit or flight) is not a position."""
from types import SimpleNamespace

import pytest

pytest.importorskip("openai")
from agent.lm_studio_client import AgentClient  # noqa: E402
from agent.skills import victory  # noqa: E402
from game.state import GameContext  # noqa: E402

VR_3F = (1, 41)


def _client():
    """A client standing in Victory Road 3F that takes one step per puzzle action."""
    c = AgentClient.__new__(AgentClient)
    c.steps = 0
    c.ctx = GameContext.OVERWORLD

    def detect():
        return c.ctx

    c.reader = SimpleNamespace(detect_context=detect, read_flag=lambda f: True, read_current_map=lambda: VR_3F,
                               read_player_pos=lambda: (c.steps, 5), read_badges=lambda: (0, 0xFF))

    c._hideout_fight = lambda call, label, auto: None
    c._plateau_side = lambda: False
    c._knows_move = lambda m: True
    c._advance_to_control = lambda tries=10: None
    c._vr_boulders = c._vr_pressed = c._vr_revealed = lambda *a, **k: set()
    c._vr_walk = lambda *a, **k: setattr(c, "steps", c.steps + 1)
    return c


def test_running_out_of_steps_in_the_cave_is_progress_not_arrival(monkeypatch):
    monkeypatch.setattr(victory.vr_route, "plan", lambda *a, **k: ("push", (99, 99), "Left"))
    msg = _client()._get_victory_road(True)
    assert not msg.startswith("Reached"), msg
    assert "Made progress" in msg and "call quest('victory_road') again" in msg


def test_on_the_plateau_side_it_does_report_arrival(monkeypatch):
    monkeypatch.setattr(victory.vr_route, "plan", lambda *a, **k: ("push", (99, 99), "Left"))
    c = _client()
    seen = []

    def side():
        seen.append(1)
        return len(seen) > 3                              # the third look says the player is out on the Plateau side
    c._plateau_side = side
    msg = c._get_victory_road(True)
    assert msg.startswith("You've reached Indigo Plateau") or msg.startswith("Reached Indigo Plateau"), msg
