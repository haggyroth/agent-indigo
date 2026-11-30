"""The League's level wall guards its DOOR, never the rooms behind it (a chain run under LEAGUE_LOSS_RULE=wall stranded itself in Lorelei's room)."""
from types import SimpleNamespace as NS

import pytest

from knowledge import story_beats as sb

pytest.importorskip("openai")
from agent.lm_studio_client import AgentClient   # noqa: E402

LORELEI, CENTER = (1, 75), (13, 0)


def client(monkeypatch, here, losses=0, levels=(40, 30, 30, 30, 30, 30), rule="wall"):
    import config
    monkeypatch.setattr(config, "LEAGUE_LOSS_RULE", rule)
    monkeypatch.setattr(config, "LEAGUE_LOSS_BUMP", 2)
    c = AgentClient.__new__(AgentClient)
    c.reader = NS(read_party=lambda: [NS(level=lv) for lv in levels], read_current_map=lambda: here, read_flag=lambda f: False)
    c.ltm = NS(data={"league_losses": losses})
    c._story = lambda: {b.key: "next" for b in sb.BEATS}
    c._ready_warned = set()
    c._bag_or_none = lambda: None
    c.ran = []
    c._get_elite_four = lambda auto: (c.ran.append(here), "driver ran")[1]
    return c


def test_the_wall_refuses_at_the_door(monkeypatch):
    c = client(monkeypatch, CENTER)
    assert c._quest_tool("elite_four").startswith("Not ready for quest('elite_four')") and not c.ran


def test_inside_a_room_the_wall_does_not_strand_the_player(monkeypatch):
    c = client(monkeypatch, LORELEI)
    assert c._quest_tool("elite_four") == "driver ran" and c.ran == [LORELEI]


@pytest.mark.parametrize("room", [(1, 75), (1, 76), (1, 77), (1, 78), (1, 79)])
def test_every_room_is_exempt_even_with_a_raised_bar(monkeypatch, room):
    c = client(monkeypatch, room, losses=30)
    assert c._quest_tool("elite_four") == "driver ran"


def test_the_loss_advice_is_not_repeated_inside_a_room(monkeypatch):
    c = client(monkeypatch, LORELEI, losses=3, levels=(80, 80, 80, 80, 80, 80), rule="advise")
    assert c._quest_tool("elite_four") == "driver ran"


def test_other_beats_keep_their_gates_inside_the_league_maps(monkeypatch):
    c = client(monkeypatch, LORELEI, levels=(25, 12, 12))
    c._get_silph_scope = lambda auto: "driver ran"
    assert c._quest_tool("rocket_hideout").startswith("Not ready for quest('rocket_hideout')")
