"""quest('fossil') (#362): which fossil it picks and what it says without one (a fake game)."""
from types import SimpleNamespace

import pytest

from game.state import GameContext

pytest.importorskip("openai")
from agent.lm_studio_client import AgentClient  # noqa: E402


def _client(flags=(), state=0, ctx=GameContext.OVERWORLD):
    c = AgentClient.__new__(AgentClient)
    c.reader = SimpleNamespace(read_flag=lambda f: f in flags, read_var=lambda n: state, detect_context=lambda: ctx)
    return c


def test_it_picks_the_first_owned_unrevived_fossil_or_the_named_one():
    c = _client(flags={0x273, 0x25E})                                  # Helix and Old Amber owned
    assert c._fossil_pick("") == "helix" and c._fossil_pick("amber") == "amber" and c._fossil_pick("aerodactyl") == "amber"
    assert _client(flags={0x273, 0x2ED, 0x25E})._fossil_pick("") == "amber"          # the Helix is already revived
    assert _client()._fossil_pick("") is None and _client()._fossil_pick("pikachu") is None


def test_the_refusals_read_right():
    assert "No fossil to revive" in _client()._fossil("")
    assert "No fossil called" in _client()._fossil("pikachu")
    assert "already revived" in _client(flags={0x25E, 0x2EE})._fossil("amber")
    assert "do not have" in _client()._fossil("helix")
    assert "open field" in _client(flags={0x25E}, ctx=GameContext.IN_MENU)._fossil("amber")


# ── the scientist's list, and a fossil left in the machine ───────────────────


def _list_client(opens_after: int, rows: int):      # rows = how long the list the GAME shows is
    """A scientist whose list starts taking input only after `opens_after` frames of text; an A on the live list picks the highlighted row."""
    c = AgentClient.__new__(AgentClient)
    game = {"frames": 0, "cursor": 0, "picked": None}
    live = lambda: game["frames"] >= opens_after and game["picked"] is None          # noqa: E731

    def tap(button):
        game["frames"] += 8
        if not live():
            return
        if button == "A":
            game["picked"] = game["cursor"]
        else:
            game["cursor"] = max(0, min(rows - 1, game["cursor"] + (1 if button == "Down" else -1)))

    c.mgba = SimpleNamespace(tap=tap, tick=lambda n: game.update(frames=game["frames"] + n), read8=lambda _a: rows - 1)
    c._menu_driver = SimpleNamespace(choice_live=live, menu_cursor=lambda: game["cursor"])
    c.reader = SimpleNamespace(detect_context=lambda: GameContext.DIALOG_OPEN)
    return c, game


@pytest.mark.parametrize("opens_after", [40, 170, 390, 900])
@pytest.mark.parametrize("row", [0, 1])
def test_the_row_asked_for_is_the_row_picked_however_long_the_text_takes(opens_after, row):
    c, game = _list_client(opens_after, rows=3)
    assert c._fossil_list_pick(row, rows=3)
    assert game["picked"] == row


def test_nothing_is_picked_if_the_list_never_opens():
    c, game = _list_client(opens_after=10**9, rows=3)
    assert not c._fossil_list_pick(1, rows=3)
    assert game["picked"] is None and game["frames"] > 0


@pytest.mark.parametrize("shown,expected", [(2, 3), (3, 2)])
def test_nothing_is_picked_from_a_list_of_another_length(shown, expected):
    c, game = _list_client(opens_after=170, rows=shown)
    assert not c._fossil_list_pick(1, rows=expected)
    assert game["picked"] is None


def test_a_fossil_left_in_the_machine_comes_out_under_its_own_name_before_the_one_asked_for():
    flags, vars_ = {0x273, 0x25E}, {0x406A: 2, 0x4069: 1}                  # the Helix is in there, ready; the Old Amber was asked for
    c = AgentClient.__new__(AgentClient)
    c.reader = SimpleNamespace(read_flag=lambda f: f in flags, read_var=lambda n: vars_[n], detect_context=lambda: GameContext.OVERWORLD,
                               read_current_map=lambda: (12, 4))
    c._talk_scientist = lambda: True
    picked = []

    def dialogue(*_a):
        state, which = vars_[0x406A], vars_[0x4069]
        if state == 2:
            flags.add({1: 0x2ED, 3: 0x2EE}[which])
            vars_[0x406A] = 0
        else:
            vars_.update({0x406A: 1, 0x4069: 3})

    def pick(row, rows):
        picked.append((row, rows))
        return True

    def walk(*_a):
        if vars_[0x406A] == 1:
            vars_[0x406A] = 2

    c._fossil_dialogue, c._fossil_list_pick, c._walk_to = dialogue, pick, walk
    c._advance_to_control = lambda tries=0: None
    c._go_to_map_tuple = lambda *_a: None
    out = c._fossil("amber")
    assert "got the Omanyte" in out and "already in the machine" in out and "got the Aerodactyl" in out, out
    assert picked == [(0, 2)]                                              # by then the Amber is the only fossil on his list
