"""Talking to a trainer in a sweep: the A that starts the challenge must land, the challenge must be pressed through to its battle, and only a talk that
really ends with no fight is reported as "did not start a battle" (the Route 19 / 21 swimmers were fights the sweep gave up on a press or a few frames early)."""
from types import SimpleNamespace

import pytest

pytest.importorskip("openai")
from agent.lm_studio_client import AgentClient  # noqa: E402
from game.state import GameContext as Ctx  # noqa: E402


class Talk:
    """One trainer at (5, 5), the player next to it at (5, 6). `presses` A presses carry the challenge to its end; then the battle opens `lag` frames later (or never)."""
    def __init__(self, presses=11, fights=True, settle=0, lag=0, drop=0):
        self.presses, self.fights, self.settle, self.lag, self.drop = presses, fights, settle, lag, drop
        self.ctx = Ctx.TRANSITIONING if settle else Ctx.OVERWORLD     # still settling from the walk: an A now is dropped
        self.left = None                                              # A presses still owed (None = no talk yet)
        self.battle_in = None                                         # frames until the battle opens once the dialog is over
        self.taps = []

    def tick(self, n=1):
        if self.settle and self.ctx == Ctx.TRANSITIONING and self.left is None:
            self.settle = max(0, self.settle - n)
            if not self.settle:
                self.ctx = Ctx.OVERWORLD
        if self.battle_in is not None:
            self.battle_in -= n
            if self.battle_in <= 0:
                self.ctx, self.battle_in = Ctx.IN_BATTLE, None

    def tap(self, b):
        self.taps.append(b)
        if b != "A" or self.ctx == Ctx.IN_BATTLE:
            return
        if self.left is None:
            if self.drop:
                self.drop -= 1                                           # the press lands on a frame the game ignores
                return
            if self.ctx == Ctx.OVERWORLD:
                self.left, self.ctx = self.presses, Ctx.TRANSITIONING   # the challenge text opens
            return                                                       # (dropped while the player settles)
        self.left -= 1
        if self.left <= 0:
            self.left = None
            if self.fights:
                self.ctx, self.battle_in = Ctx.OVERWORLD, self.lag
                if not self.lag:
                    self.ctx, self.battle_in = Ctx.IN_BATTLE, None
            else:
                self.ctx = Ctx.OVERWORLD


def _client(t: Talk) -> AgentClient:
    c = AgentClient.__new__(AgentClient)
    c.reader = SimpleNamespace(detect_context=lambda: t.ctx, read_player_pos=lambda: (5, 6))
    c.mgba = SimpleNamespace(tap=t.tap, tick=t.tick)
    c._trainer_live_pos = lambda x, y: (5, 5)
    c._approach_adjacent = lambda x, y: True
    c._facing_dir = lambda *a: "Up"

    def advance(tries=10):                                               # the real one: press A while not on the field / in a battle, at most `tries` times
        for _ in range(tries):
            if t.ctx in (Ctx.OVERWORLD, Ctx.IN_BATTLE):
                break
            t.tap("A")
            t.tick(10)
        return t.ctx
    c._advance_to_control = advance
    return c


def test_a_challenge_that_takes_eleven_presses_still_starts_the_battle():
    t = Talk(presses=11)
    assert _client(t)._talk_to_trainer(5, 5) == (True, True)


def test_the_battle_that_opens_a_few_frames_after_the_dialog_is_still_a_battle():
    t = Talk(presses=4, lag=25)
    assert _client(t)._talk_to_trainer(5, 5) == (True, True)


def test_it_waits_for_the_player_to_settle_before_pressing_A():
    t = Talk(presses=3, settle=60)                                         # the walk's last step is still finishing
    assert _client(t)._talk_to_trainer(5, 5) == (True, True)
    assert t.taps.index("A") >= 0 and t.taps.count("A") == 1 + 3           # the first A was not wasted on the settling step


def test_an_A_the_game_ignored_is_pressed_again():
    t = Talk(presses=3, drop=2)
    assert _client(t)._talk_to_trainer(5, 5) == (True, True)


def test_a_trainer_who_is_not_a_fighter_is_reported_as_no_battle():
    t = Talk(presses=3, fights=False)
    assert _client(t)._talk_to_trainer(5, 5) == (False, True)


def test_a_battle_that_started_on_its_own_while_we_waited_is_taken_as_it_is():
    t = Talk(settle=500)
    t.ctx = Ctx.IN_BATTLE                                                  # its line of sight got there first
    assert _client(t)._talk_to_trainer(5, 5) == (True, True)
    assert "A" not in t.taps
