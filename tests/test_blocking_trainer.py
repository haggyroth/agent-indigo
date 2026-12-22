"""walk_to never plays a battle: the person in the only way through is talked to, and what comes of it is handed back."""
from types import SimpleNamespace as NS

import pytest

pytest.importorskip("openai")

from agent.lm_studio_client import AgentClient  # noqa: E402
from game.constants import Addr  # noqa: E402
from game.state import GameContext  # noqa: E402


def _client(trainer=True):
    c = AgentClient.__new__(AgentClient)
    ctx = {"now": GameContext.OVERWORLD}

    def tap(button):
        if button == "A":
            ctx["now"] = GameContext.IN_BATTLE
    c.reader = NS(detect_context=lambda: ctx["now"], read_player_pos=lambda: (0, 0))
    c.mgba = NS(tap=tap, tick=lambda n=1: None, read32=lambda a: Addr.BATTLE_TYPE_TRAINER if a == Addr.BATTLE_TYPE_FLAGS and trainer else 0)
    c._auto_fight = lambda: pytest.fail("the battle is the model's")
    return c


def test_a_battle_with_the_blocker_is_left_on_screen():
    c = _client()
    assert c._engage_blocking_npc((0, 0), (2, 0), [[True] * 3], 3, 1, {(1, 0)}, set())
    assert c.reader.detect_context() == GameContext.IN_BATTLE


def test_the_answer_says_whose_battle_it_is():
    said = _client()._blocker_battle(2, 0)
    assert "TRAINER battle started" in said and "(2,0)" in said and "use_move" in said
    assert "wild battle started" in _client(trainer=False)._blocker_battle(2, 0)
