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


# ── a whiteout is counted BEFORE the wall reads the count ─────────────────────────────────────────────

BASE_BAR = (54, 46, 46, 46, 46, 46)        # exactly the Elite Four's base levels: one loss (bump 2) raises them to 56 / 48


def after_a_whiteout(monkeypatch, *, flags=(), here=CENTER, losses=0):
    """The player was in Lorelei's room at the last call and is now at the Center; `ltm` really counts."""
    c = client(monkeypatch, here, losses=losses, levels=BASE_BAR)
    c._league_room = LORELEI
    c.reader.read_flag = lambda f: f in flags
    c.ltm.add_league_loss = lambda: c.ltm.data.__setitem__("league_losses", c.ltm.data["league_losses"] + 1) or c.ltm.data["league_losses"]
    return c


def test_the_wall_already_counts_the_loss_that_just_happened(monkeypatch):
    """Was one loss behind: the count only moved inside the walker, AFTER this gate, so the first retry met the old bar and went straight back in."""
    c = after_a_whiteout(monkeypatch)
    assert c._quest_tool("elite_four").startswith("Not ready for quest('elite_four')") and not c.ran
    assert c.ltm.data["league_losses"] == 1 and c._league_room is None


def test_a_loss_is_counted_once_however_many_calls_follow(monkeypatch):
    c = after_a_whiteout(monkeypatch)
    for _ in range(3):
        c._quest_tool("elite_four")
    assert c.ltm.data["league_losses"] == 1


@pytest.mark.parametrize("flags,here", [((0x4BC,), CENTER), ((), (1, 80)), ((0x82C,), CENTER)])
def test_a_win_is_not_a_loss(monkeypatch, flags, here):
    """The Champion's flag, the Hall of Fame map and a cleared game all mean the way out of the rooms was a WIN."""
    c = after_a_whiteout(monkeypatch, flags=flags, here=here)
    c._get_elite_four = lambda auto: "driver ran"
    c._quest_tool("elite_four")
    assert c.ltm.data["league_losses"] == 0


def test_inside_a_room_nothing_is_counted(monkeypatch):
    c = after_a_whiteout(monkeypatch, here=(1, 76))
    assert c._quest_tool("elite_four") == "driver ran" and c.ltm.data["league_losses"] == 0


def test_grinds_depth_floor_includes_the_loss_just_taken(monkeypatch):
    from knowledge.beat_readiness import NEEDS
    c = after_a_whiteout(monkeypatch)
    c.reader.read_badges = lambda: (0, 0xFF)
    assert c._league_floor() == NEEDS["elite_four"].floor + 2          # bump 2 x 1 loss, not the stale 0


def test_a_state_reload_is_not_a_whiteout(monkeypatch):
    """Loading the pre-League slot from inside a room lands at the Center: the room the last call left us in belongs to the timeline being replaced, so it must not count as a loss."""
    c = after_a_whiteout(monkeypatch)
    c.mgba = NS(load_state=lambda slot: True)
    c.reader.reset_caches = lambda: None
    assert c._load_slot(3) == "State loaded from slot 3."
    assert c._league_room is None
    c._get_elite_four = lambda auto: "driver ran"
    c._quest_tool("elite_four")
    assert c.ltm.data["league_losses"] == 0


def test_the_supply_warning_comes_back_after_each_whiteout(monkeypatch):
    """A run was warned once per session that it had no Potions, then walked in empty-handed up to thirty times."""
    c = client(monkeypatch, CENTER, losses=1, levels=(80, 80, 80, 80, 80, 80), rule="off")
    c._bag_or_none = lambda: {}
    assert "Potions" in c._quest_tool("elite_four") and not c.ran
    assert c._quest_tool("elite_four") == "driver ran"
    c.ltm.data["league_losses"] = 2
    assert "Potions" in c._quest_tool("elite_four")
    assert c._quest_tool("elite_four") == "driver ran"
