"""quest('<gym>') travels to ITS gym, whatever the badge order says is owed next (watched run 2026-12-06: quest('blaine') ping-ponged Cinnabar <-> Saffron Gym)."""
from types import SimpleNamespace as NS

import pytest

pytest.importorskip("openai")
from agent.lm_studio_client import AgentClient   # noqa: E402
from agent.skills.gymquest import GYMS            # noqa: E402
from game.state import GameContext                # noqa: E402


@pytest.mark.parametrize("key", list(GYMS))
def test_in_the_town_the_quest_goes_to_its_own_gym_map(key):
    town, gym, _leader, _badge = GYMS[key]
    c = AgentClient.__new__(AgentClient)
    where = {"map": town}
    c.reader = NS(read_current_map=lambda: where["map"], detect_context=lambda: GameContext.OVERWORLD)
    asked = []

    def go_to(dest, **kw):
        asked.append(dest)
        where["map"] = gym
        return "Arrived."
    c._go_to = go_to
    c._challenge_leader = lambda: "A gym battle started."
    c._get_gym(key)
    assert asked == [f"map:{gym[0]},{gym[1]}"]
