"""Playing on after the credits: the model is told the game is over, cannot undo the win, is sent to the next step that is actually open, and is not told it never saved."""
import copy
from types import SimpleNamespace as NS

import pytest

from game.state import GameContext, GameState
from knowledge import navigation as nav
from memory.long_term import DEFAULTS
from knowledge.readiness import assess
from knowledge.system_prompt import build_system_prompt

CLEARED = ["beat_giovanni", "hall_of_fame"]


def _state(bank=3, map_id=0):
    return GameState(context=GameContext.OVERWORLD, map_bank=bank, map_id=map_id, player_x=6, player_y=8, badges=8, badge_bits=0xFF, party=[], party_count=0, screen_fading=False)


def _prompt(milestones):
    ltm = NS(data={**copy.deepcopy(DEFAULTS), "badges_earned": 8, "milestones": milestones})
    return build_system_prompt(ltm, NS(get_loss_lessons=lambda _e: ""), _state(), use_vision=False)


# ── 1. goal, objective, direction ────────────────────────────────────────────

def test_eight_badges_without_the_hall_of_fame_still_points_at_the_league():
    assert nav.derive_phase(_state(), ["beat_giovanni"]) == "post_giovanni_to_league"
    assert nav.get_travel_direction(_state(), ["beat_giovanni"]) == "N"
    p = _prompt(["beat_giovanni"])
    assert "Goal: defeat all 8 Gym Leaders" in p and "Objective: Defeat the Elite Four" in p


def test_the_hall_of_fame_is_a_phase_of_its_own_with_no_direction():
    assert nav.derive_phase(_state(), CLEARED) == "post_game"
    assert nav.get_travel_direction(_state(), CLEARED) is None


@pytest.mark.parametrize("bank,map_id", [(3, 0), (3, 1), (3, 12), (4, 0)])
def test_no_route_guidance_after_the_clear_names_the_league_as_the_objective(bank, map_id):
    g = nav.get_route_guidance(_state(bank, map_id), CLEARED)
    assert "the story is finished" in g
    assert "Defeat the Elite Four:" not in g and "Victory Road" not in g and "Travel direction" not in g


def test_the_system_prompt_after_the_clear_does_not_ask_for_the_elite_four():
    p = _prompt(CLEARED)
    assert "already beaten" in p and "You are the Champion" in p
    for stale in ("Goal: defeat all 8", "Objective: Defeat the Elite Four", "generally press Up", "Beating the game (8 badges, then the Elite Four) is the main objective"):
        assert stale not in p, stale


def test_the_pokedex_reminder_stops_calling_the_game_the_main_objective():
    party = [NS(current_hp=100, max_hp=100, level=60, nickname="A", species_name="Golem", species_id=76, move_ids=[89], move_names=["Earthquake"], pp=[10], status="healthy")]

    def text(clear):
        return next(n.text for n in assess(party, balls=19, potions=9, dex=(54, 125), gyms_beaten=["Brock", "Misty", "Lt. Surge", "Erika", "Koga", "Sabrina", "Blaine", "Giovanni"], game_clear=clear) if n.code == "dex")

    assert "Beating the game stays the main objective" in text(False)
    assert "main objective" not in text(True) and "54/151" in text(True)


# ── 2. load_state cannot undo the win ────────────────────────────────────────

pytest.importorskip("openai")
from agent.lm_studio_client import AgentClient          # noqa: E402
from agent.skills import league                         # noqa: E402


class SlotMgba:
    """An emulator whose whole state is one bit: is the game cleared?"""

    def __init__(self, cleared, slots):
        self.cleared, self.slots, self.files = cleared, dict(slots), {}

    def load_state(self, slot):
        if slot not in self.slots:
            return False
        self.cleared = self.slots[slot]
        return True

    def save_state_file(self, path):
        self.files[path] = self.cleared
        return True

    def load_state_file(self, path):
        self.cleared = self.files[path]
        return True


def _loader(cleared, slots):
    c = AgentClient.__new__(AgentClient)
    c.mgba = SlotMgba(cleared, slots)
    c.reader = NS(read_flag=lambda f: f == league.FLAG_GAME_CLEAR and c.mgba.cleared, reset_caches=lambda: None)
    return c


def test_a_slot_from_before_the_champion_is_refused_and_the_game_is_put_back():
    c = _loader(cleared=True, slots={3: False})
    out = c._execute_inner("load_state", '{"slot": 3}')
    assert "NOT loaded" in out and "undo the Hall of Fame" in out
    assert c.mgba.cleared is True


def test_a_slot_saved_after_the_win_loads():
    c = _loader(cleared=True, slots={9: True})
    assert c._execute_inner("load_state", '{"slot": 9}') == "State loaded from slot 9."


def test_before_the_win_every_slot_loads():
    c = _loader(cleared=False, slots={3: False})
    assert c._execute_inner("load_state", '{"slot": 3}') == "State loaded from slot 3."


def test_an_empty_slot_is_still_reported_after_the_win():
    c = _loader(cleared=True, slots={})
    assert "FAILED" in c._execute_inner("load_state", '{"slot": 2}')
    assert c.mgba.cleared is True


# ── 3. the Sevii quests name the step that is open ───────────────────────────

from knowledge import sevii as sv                       # noqa: E402


def _sevii(flags, caught=54, one_island_var=4):
    c = AgentClient.__new__(AgentClient)
    c.reader = NS(read_flag=lambda f: f in flags, read_var=lambda v: one_island_var if v == sv.VAR_ONE_ISLAND else 0,
                  read_pokedex=lambda: (caught, 125), detect_context=lambda: GameContext.OVERWORLD)
    return c


QUESTS = ["_get_network_machine", "_get_sevii_sapphire", "_get_icefall_cave", "_get_sevii_ruby"]
JUST_CLEARED = {sv.FLAG_GAME_CLEAR, sv.FLAG_VISITED_ONE_ISLAND}


@pytest.mark.parametrize("quest", QUESTS)
def test_short_of_the_national_dex_every_sevii_quest_says_how_many_to_catch(quest):
    out = getattr(_sevii(JUST_CLEARED), quest)()
    assert "catch 6 more species (54/60 caught" in out and "quest('national_dex')" in out
    assert "sevii_ruby" not in out and "sevii_sapphire" not in out


@pytest.mark.parametrize("quest", QUESTS)
def test_with_sixty_caught_they_point_at_prof_oak(quest):
    assert "Prof. Oak is ready to give it: quest('national_dex')" in getattr(_sevii(JUST_CLEARED, caught=60), quest)()


@pytest.mark.parametrize("quest", [q for q in QUESTS if q != "_get_sevii_ruby"])
def test_with_the_national_dex_they_point_at_the_ruby(quest):
    out = getattr(_sevii(JUST_CLEARED | {sv.FLAG_NATIONAL_DEX}, caught=60), quest)()
    assert out.endswith("comes after Celio's Ruby and the Rainbow Pass: quest('sevii_ruby').")


def test_with_the_rainbow_pass_the_network_machine_points_past_the_scientist_first():
    have = JUST_CLEARED | {sv.FLAG_NATIONAL_DEX}
    assert "quest('icefall_cave')" in _sevii(have, one_island_var=5)._get_network_machine()
    assert _sevii(have | {sv.FLAG_LORELEI_RESCUED}, one_island_var=5)._get_network_machine() == "Celio still needs the Sapphire: quest('sevii_sapphire')."


# ── 4. the Hall of Fame's autosave is a save ─────────────────────────────────

from game import league_ending as le                    # noqa: E402
from knowledge.readiness import battles_total, save_note  # noqa: E402
from memory.long_term import LongTermMemory             # noqa: E402


def _ending_client(monkeypatch, tmp_path, *, live, booting, finished=True):
    c = AgentClient.__new__(AgentClient)
    c.ltm = LongTermMemory(tmp_path / "progress.json")
    c.mgba = NS()
    c.reader = NS(read_flag=lambda f: f == league.FLAG_GAME_CLEAR, reset_caches=lambda: None)
    game = {"live": live, "booting": booting, "played": 0, "marker_while_playing": None}

    def play(_m, _r):
        game["played"] += 1
        game["marker_while_playing"] = LongTermMemory(c.ltm.path).data["league_ending"]      # as a checkpoint taken now would see it
        game.update(live=False, booting=False)
        return finished

    monkeypatch.setattr(le, "ending_live", lambda _m, _r: game["live"])
    monkeypatch.setattr(le, "booting", lambda _r: game["booting"])
    monkeypatch.setattr(le, "play_out", play)
    return c, game


def test_after_the_credits_the_model_is_not_told_it_never_saved(monkeypatch, tmp_path):
    c, _game = _ending_client(monkeypatch, tmp_path, live=True, booting=False)
    c.ltm.data.update(badges_earned=8, battles_won=300)
    assert save_note(8, battles_total(c.ltm.data), c.ltm.data["saved_badges"], c.ltm.data["saved_battles"]) == "you have never saved the game"
    c._finish_league_ending()
    d = c.ltm.data
    assert save_note(8, battles_total(d), d["saved_badges"], d["saved_battles"]) == ""


# ── 5. a run stopped between the soft reset and the title screen ─────────────

def test_the_journal_says_the_ending_is_on_while_it_plays_and_not_after(monkeypatch, tmp_path):
    c, game = _ending_client(monkeypatch, tmp_path, live=True, booting=False)
    c._finish_league_ending()
    assert game["marker_while_playing"] is True
    assert LongTermMemory(c.ltm.path).data["league_ending"] is False


def test_a_resume_in_the_boot_frames_finishes_the_ending(monkeypatch, tmp_path):
    c, game = _ending_client(monkeypatch, tmp_path, live=False, booting=True)
    c.ltm.data["league_ending"] = True
    assert c._finish_league_ending().startswith("HALL OF FAME: you WON")
    assert game["played"] == 1 and c.ltm.data["league_ending"] is False


def test_the_same_frames_without_the_marker_are_a_new_game_and_left_alone(monkeypatch, tmp_path):
    c, game = _ending_client(monkeypatch, tmp_path, live=False, booting=True)
    assert c._finish_league_ending() == "" and game["played"] == 0


def test_a_stale_marker_is_dropped_when_no_save_ever_loads(monkeypatch, tmp_path):
    c, game = _ending_client(monkeypatch, tmp_path, live=False, booting=True, finished=False)
    c.ltm.data["league_ending"] = True
    assert c._finish_league_ending() == ""
    assert c.ltm.data["league_ending"] is False and c.ltm.data["milestones"] == []


def test_play_out_gives_up_on_a_boot_that_never_loads_a_save():
    pressed, frames = [], []
    mgba = NS(read32=lambda _a: 0x080EC7F9, read8=lambda _a: 0, tap=pressed.append, run_frames=frames.append)
    reader = NS(read_current_map=lambda: (0, 0), read_party_fresh=lambda: [])
    assert not le.play_out(mgba, reader)
    assert pressed == [] and sum(frames) < 2 * le.MAX_BOOT_FRAMES
