"""After the Champion: the Hall of Fame, the credits, the soft reset, Continue and the quest-log recap are played out by the harness, and a win is never booked as a loss."""
from types import SimpleNamespace as NS

import pytest

from game import league_ending as le
from game.constants import Addr
from game.state import GameContext

OW, CREDITS, TITLE, BOOT = Addr.CB2_OVERWORLD, Addr.CB2_CREDITS, 0x08078B9D, 0x080EC7F9
PALLET = (3, 0)


class FakeGame:
    """A scripted emulator + reader: a list of screens, each left by its own button ('' = by waiting)."""

    def __init__(self, screens):
        self.screens = list(screens)                    # (cb2, quest_log_state, map, context, leaves_on)
        self.presses = []                               # (button, the screen it was pressed on)
        self.i = 0

    def _now(self):
        return self.screens[self.i]

    def _leave(self, how):
        if self.i < len(self.screens) - 1 and self._now()[4] == how:
            self.i += 1

    def read32(self, addr):
        assert addr == Addr.GMAIN_CALLBACK2
        return self._now()[0]

    def read8(self, addr):
        assert addr == Addr.QUEST_LOG_STATE
        return self._now()[1]

    def read_current_map(self):
        return self._now()[2]

    def read_party_fresh(self):
        return [] if self._now()[2] == (0, 0) else ["Golem"]

    def detect_context(self):
        return self._now()[3]

    def tap(self, button):
        self.presses.append((button, self.i))
        self._leave(button)

    def run_frames(self, n):
        self._leave("")


T, F = GameContext.TRANSITIONING, GameContext.OVERWORLD
WHOLE_ENDING = [
    (OW, 1, (1, 80), T, "A"),                   # 0 Oak's speech in the Hall of Fame
    (CREDITS, 1, (3, 44), GameContext.IN_MENU, ""),   # 1 the credits, on a map the player is not on
    (BOOT, 0, (0, 0), T, ""),                   # 2 the soft reset: nothing loaded yet
    (TITLE, 0, (1, 80), T, "A"),                # 3 the title screen → Continue
    (OW, 2, (1, 76), F, "B"),                   # 4 the recap replays Bruno's room, and reads as OVERWORLD
    (OW, 3, PALLET, T, "B"),                    # 5 "Previously on your quest…"
    (OW, 0, PALLET, GameContext.DIALOG_OPEN, "B"),    # 6 Oak's welcome home
    (OW, 0, PALLET, F, "never"),                # 7 control
]


@pytest.mark.parametrize("screen", [0, 1, 3, 4, 5])
def test_every_stage_that_can_be_recognised_is(screen):
    g = FakeGame(WHOLE_ENDING[screen:])
    assert le.ending_live(g, g)


@pytest.mark.parametrize("screen", [6, 7])
def test_the_field_after_it_is_not(screen):
    g = FakeGame(WHOLE_ENDING[screen:])
    assert not le.ending_live(g, g)


def test_unreadable_is_not_an_ending():
    assert not le.ending_live(None, None)


def test_it_plays_to_free_control_with_the_right_button_on_each_screen():
    g = FakeGame(WHOLE_ENDING)
    assert le.play_out(g, g)
    assert g.i == len(WHOLE_ENDING) - 1
    on = {}
    for button, screen in g.presses:
        on.setdefault(screen, set()).add(button)
    assert on == {0: {"A"}, 3: {"A"}, 4: {"B"}, 5: {"B"}, 6: {"B"}, 7: {"B"}}      # nothing at all during the credits (1) or the reset (2)


def test_no_save_to_continue_from_means_no_input_and_no_new_game():
    g = FakeGame([(TITLE, 0, (0, 0), T, "never")])
    assert not le.play_out(g, g, max_frames=3000)
    assert g.presses == []


# ── the skill side ────────────────────────────────────────────────────────────

pytest.importorskip("openai")
from agent.lm_studio_client import AgentClient          # noqa: E402
from agent.skills import league                         # noqa: E402


class FakeLtm:
    def __init__(self):
        self.data = {"milestones": [], "league_losses": 0}

    def add_milestone(self, name, note=""):
        if name in self.data["milestones"]:
            return False
        self.data["milestones"].append(name)
        return True

    def add_league_loss(self):
        self.data["league_losses"] += 1
        return self.data["league_losses"]

    def save(self):
        pass


def _client(monkeypatch, flags, finished=True, live=True):
    c = AgentClient.__new__(AgentClient)
    c.ltm = FakeLtm()
    c.mgba = NS()
    c.reader = NS(read_flag=lambda f: f in flags, reset_caches=lambda: None)
    state = {"live": live}
    monkeypatch.setattr(le, "booting", lambda _r: False)

    def play(_m, _r):
        state["live"] = not finished
        return finished

    monkeypatch.setattr(le, "ending_live", lambda _m, _r: state["live"])
    monkeypatch.setattr(le, "play_out", play)
    return c


def test_a_finished_ending_records_the_hall_of_fame_and_forgets_the_room(monkeypatch):
    c = _client(monkeypatch, {league.FLAG_GAME_CLEAR})
    c._league_room = (1, 79)
    note = c._finish_league_ending()
    assert note.startswith("HALL OF FAME: you WON")
    assert c.ltm.data["milestones"] == ["hall_of_fame"]
    assert c._league_room is None


def test_after_the_network_machine_it_is_the_rematch(monkeypatch):
    c = _client(monkeypatch, {league.FLAG_GAME_CLEAR, league.FLAG_NETWORK_MACHINE})
    c._finish_league_ending()
    assert c.ltm.data["milestones"] == ["league_rematch"]


def test_an_ending_that_does_not_finish_says_so_and_records_nothing(monkeypatch):
    c = _client(monkeypatch, {league.FLAG_GAME_CLEAR}, finished=False)
    assert "did not reach free control" in c._finish_league_ending()
    assert c.ltm.data["milestones"] == []


def test_a_tool_chosen_for_the_credits_screen_does_not_run(monkeypatch):
    c = _client(monkeypatch, {league.FLAG_GAME_CLEAR})
    c._execute_budgeted = lambda *_a: pytest.fail("the tool ran")
    out = c._execute("go_to", '{"destination": "Indigo Plateau"}')
    assert out.startswith("go_to was not run. HALL OF FAME: you WON")


def test_a_tool_that_walks_into_the_ending_gets_the_win_appended(monkeypatch):
    c = _client(monkeypatch, {league.FLAG_GAME_CLEAR}, live=False)
    calls = iter([False, True])
    monkeypatch.setattr(le, "ending_live", lambda _m, _r: next(calls))
    c._execute_budgeted = lambda *_a: "Used Earthquake. You won."
    out = c._execute("use_move", '{"move": "Earthquake"}')
    assert out.startswith("Used Earthquake. You won.\nHALL OF FAME: you WON")


# ── quest('elite_four') ───────────────────────────────────────────────────────

def _quest_client(maps, flags_at):
    """A client whose map reads walk through `maps`; flags_at(i) is the set of flags on at read i."""
    c = AgentClient.__new__(AgentClient)
    c.ltm = FakeLtm()
    c.mgba = NS(tick=lambda *_a: None, tap=lambda *_a: None)
    at = {"i": -1}

    def current_map():
        at["i"] = min(at["i"] + 1, len(maps) - 1)
        return maps[at["i"]]

    c.reader = NS(read_current_map=current_map, read_player_pos=lambda: (6, 8), read_badges=lambda: (8, 0xFF),
                  detect_context=lambda: GameContext.OVERWORLD, read_flag=lambda f: f in flags_at(at["i"]))
    c._hideout_fight = lambda *_a: ""
    c._hideout_travel = lambda *_a: "travelling"
    c._fly_to = lambda *_a: "no"
    c._level_cap_block = lambda: ""
    return c


def test_ending_up_in_pallet_with_the_game_cleared_is_not_a_loss():
    c = _quest_client([(1, 79), PALLET], lambda _i: {league.FLAG_GAME_CLEAR})
    out = c._get_elite_four()
    assert "you are the Champion" in out
    assert c.ltm.data["league_losses"] == 0 and c._league_room is None


def test_a_whiteout_before_the_game_is_cleared_is_still_a_loss():
    c = _quest_client([(1, 76), league.CENTER_1F], lambda _i: set())
    c._league_prep = lambda _call: "healed"
    c._walk_to = lambda *_a: None
    c._get_elite_four()
    assert c.ltm.data["league_losses"] == 1
