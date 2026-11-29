"""save_game presses only A (press-waste audit 2026-11-29): both prompts default to YES, so the Down + Up liveness probe before each answer — 8 of the real run's 24 presses — bought nothing. No emulator."""
import pytest

pytest.importorskip("openai")

from agent.lm_studio_client import AgentClient   # noqa: E402
from game.constants import Addr                   # noqa: E402
from game.state import GameContext                # noqa: E402


class Mgba:
    def __init__(self, saves_after):
        self.taps, self.counter, self.saves_after = [], 7, saves_after

    def read32(self, addr):
        return self.counter if addr == Addr.SAVE_COUNTER else 0

    def tap(self, b):
        self.taps.append(b)
        if self.taps.count("A") >= self.saves_after:
            self.counter = 8                          # the second YES wrote the file

    def tick(self, n=1):
        pass


class Reader:
    def detect_context(self):
        return GameContext.OVERWORLD


class Menus:
    def open_menu(self, name):
        return "Save prompt is up"

    def close_menus(self):
        return "closed"

    def choice_live(self):
        raise AssertionError("save_game must not probe the cursor")

    def answer_prompt(self, answer):
        raise AssertionError("save_game must not answer through the probe-based helper")


class Ltm:
    def __init__(self):
        self.data = {"badges_earned": 2}

    def save(self):
        pass


def test_save_game_answers_both_prompts_with_plain_a_presses():
    c = AgentClient.__new__(AgentClient)
    c.mgba, c.reader, c._menu_driver, c.ltm = Mgba(saves_after=2), Reader(), Menus(), Ltm()
    c._advance_to_control = lambda tries=10: GameContext.OVERWORLD
    out = c._save_game()
    assert out.startswith("Saved the game (save #8)"), out
    assert c.mgba.taps == ["A", "A"], c.mgba.taps                 # it was Down, Up, Down, Up, A, ... : 24 presses for the whole save


def test_save_game_reports_a_save_that_never_happened():
    c = AgentClient.__new__(AgentClient)
    c.mgba, c.reader, c._menu_driver, c.ltm = Mgba(saves_after=999), Reader(), Menus(), Ltm()
    c._advance_to_control = lambda tries=10: GameContext.OVERWORLD
    assert "didn't save" in c._save_game()
    assert set(c.mgba.taps) == {"A"} and len(c.mgba.taps) == 8   # bounded: eight tries, never a stray direction
