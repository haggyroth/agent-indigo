"""The gift-Pokémon nickname hand-off, without the emulator (the real game: tests/live/test_gift_nickname_live.py)."""
from types import SimpleNamespace as NS

import pytest

from agent.skills import gift_nickname as gn
from game.state import GameContext


class Game:
    """A nickname box -> naming screen -> a closing text box -> the field."""

    def __init__(self, screen="box"):
        self.screen, self.typed, self.pressed = screen, None, []

    def tap(self, b):
        self.pressed.append(b)
        if self.screen == "text" and b == "B":
            self.screen = "field"

    def tick(self, _n):
        pass

    def answer(self, a):
        assert self.screen == "box"
        self.screen = "keyboard" if a == "yes" else "text"
        return a


@pytest.fixture
def host(monkeypatch):
    game = Game()

    class Naming:
        def __init__(self, _m):
            pass

        def active(self):
            return game.screen == "keyboard"

        def enter_name(self, name):
            if "@" in name:
                return "Can't type '@'"
            game.typed, game.screen = name, "text"
            return f"Named it {name!r}."

        def abort(self):
            game.screen = "text"
            return True

    monkeypatch.setattr(gn, "NamingDriver", Naming)
    h = gn.GiftNicknameMixin()
    h._gift_nick, h._quest_opts, h.mgba = None, [], game
    h._menu = NS(choice_live=lambda: game.screen == "box", answer_prompt=game.answer)
    h._menus = h._menu
    h.reader = NS(detect_context=lambda: GameContext.OVERWORLD if game.screen == "field" else GameContext.DIALOG_OPEN)
    return h


def test_the_handoff_names_both_answers(host):
    out = host._gift_nick_handoff("Eevee", "Took the Eevee.")
    assert out.startswith("Took the Eevee.") and "answer_prompt('yes')" in out and "enter_name(" in out and "keep EEVEE" in out


@pytest.mark.parametrize("start", ["box", "keyboard"])
def test_enter_name_names_it_and_plays_back_to_the_field(host, start):
    host.mgba.screen = start
    host._gift_nick_handoff("Eevee", "")
    out = host._gift_nick_enter("Biscuit")
    assert out == "Named it 'Biscuit'. Back on the field." and host.mgba.typed == "Biscuit" and host._gift_nick is None
    assert "A" not in host.mgba.pressed


def test_yes_opens_the_keyboard_and_keeps_waiting(host):
    host._gift_nick_handoff("Kabuto", "")
    assert "naming screen is open" in host._gift_nick_answer("yes")
    assert host.mgba.screen == "keyboard" and host._gift_nick == "Kabuto"


@pytest.mark.parametrize("start", ["box", "keyboard"])
def test_no_keeps_the_species_name(host, start):
    host.mgba.screen = start
    host._gift_nick_handoff("Porygon", "")
    assert host._gift_nick_answer("no") == "Kept the name PORYGON. Back on the field."
    assert host.mgba.typed is None and host._gift_nick is None


def test_a_name_that_cannot_be_typed_leaves_the_keyboard_to_the_model(host):
    host.mgba.screen = "keyboard"
    host._gift_nick_handoff("Abra", "")
    assert host._gift_nick_enter("@@") == "Can't type '@'"
    assert host._gift_nick == "Abra" and host.mgba.screen == "keyboard"


def test_nothing_is_intercepted_without_a_gift_waiting(host):
    assert host._gift_nick_answer("yes") is None and host._gift_nick_enter("Biscuit") is None
    assert host.mgba.screen == "box"


def test_other_work_waits_for_the_name_and_resumes_after(host):
    host._gift_nick_handoff("Omanyte", "")
    assert "still waiting for its name" in host._gift_nick_open()
    host.mgba.screen = "field"
    assert host._gift_nick_open() == "" and host._gift_nick is None


@pytest.mark.parametrize("words,wanted", [([], True), (["chan"], True), (["chan", "nonick"], False), (["defaults"], False)])
def test_nonick_and_defaults_opt_out(host, words, wanted):
    assert host._gift_nick_wanted(words) is wanted
