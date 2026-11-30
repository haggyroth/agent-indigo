"""grind() with no level balances to the League's depth floor once every badge is won (the wall's bar and the grind's "balanced" must agree)."""
from types import SimpleNamespace as NS

import pytest

pytest.importorskip("openai")
from agent.lm_studio_client import AgentClient   # noqa: E402


def client(monkeypatch, badges=0xFF, champ=False, losses=0, rule="wall", gyms=("brock",)):
    import config
    monkeypatch.setattr(config, "LEAGUE_LOSS_RULE", rule)
    monkeypatch.setattr(config, "LEAGUE_LOSS_BUMP", 2)
    c = AgentClient.__new__(AgentClient)
    c.reader = NS(read_badges=lambda: (0, badges), read_flag=lambda f: champ and f == 0x4BC)
    c.ltm = NS(data={"league_losses": losses, "gyms_beaten": list(gyms)})
    return c


def party(*levels):
    return [NS(level=lv) for lv in levels]


def test_the_raised_wall_floor_beats_the_balance_floor(monkeypatch):
    c = client(monkeypatch, losses=6)                          # base floor + 6 losses x 2 = L58 (the run that dead-ended)
    from knowledge.beat_readiness import league_need
    want = league_need(6, 2).floor
    assert want > 63 - 7                                        # the case that dead-ended: balanced at top-7 while the wall wanted more
    assert c._grind_floor_now(party(63, 56, 56, 56, 56, 56), 0) == want


def test_without_the_wall_rule_the_base_floor_applies(monkeypatch):
    c = client(monkeypatch, losses=30, rule="advise")
    from knowledge.beat_readiness import NEEDS
    assert c._league_floor() == NEEDS["elite_four"].floor


def test_before_the_eighth_badge_or_after_the_champion_the_floor_is_untouched(monkeypatch):
    assert client(monkeypatch, badges=0x7F)._league_floor() == 0
    assert client(monkeypatch, champ=True)._league_floor() == 0


def test_a_target_level_grind_ignores_the_league_floor(monkeypatch):
    c = client(monkeypatch, losses=3)
    assert c._grind_floor_now(party(63, 56), 60) == 53         # grind(60): the ace's session, floor = 60 - 7 (unbalanced mode)
