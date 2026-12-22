"""Automatic fighting stops and leaves the battle to the model once our accuracy is badly lowered."""
from types import SimpleNamespace as NS

import pytest

from game.constants import Addr
from game.state import GameContext


def client(accuracy: int, trainer: bool = False, at_a_turn: bool = True, ctx=GameContext.IN_BATTLE):
    pytest.importorskip("openai")
    from agent.lm_studio_client import AgentClient
    c = AgentClient.__new__(AgentClient)
    words = {Addr.BATTLE_MAIN_FUNC: Addr.BATTLE_MAIN_ACTION_SELECT if at_a_turn else 0, Addr.BATTLE_TYPE_FLAGS: Addr.BATTLE_TYPE_TRAINER if trainer else 0}
    c.mgba = NS(read32=lambda a: words.get(a, 0))
    c.reader = NS(detect_context=lambda: ctx, read_stat_stages=lambda battler: {"accuracy": accuracy} if accuracy else {}, read_party=lambda: [])
    c.nuzlocke = None
    return c


@pytest.mark.parametrize("accuracy, stops", [(0, False), (-1, False), (-2, False), (-3, True), (-6, True), (1, False)])
def test_three_stages_of_lost_accuracy_hand_the_battle_back(accuracy, stops):
    assert bool(client(accuracy)._hand_back_reason()) is stops


def test_fleeing_is_offered_only_from_a_wild_battle():
    assert "flee_battle" in client(-6)._hand_back_reason()
    against_a_trainer = client(-6, trainer=True)._hand_back_reason()
    assert "switch_pokemon" in against_a_trainer and "flee_battle" not in against_a_trainer


def test_stages_are_not_judged_between_battles_or_before_a_turn():
    # Until ours is sent out, the battle struct still holds the last battle's stages.
    assert client(-6, at_a_turn=False)._hand_back_reason() == ""
    assert client(-6, ctx=GameContext.OVERWORLD)._hand_back_reason() == ""
