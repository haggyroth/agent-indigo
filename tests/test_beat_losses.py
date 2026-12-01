"""A whiteout inside a story beat raises that beat's level bar and removes 'call again to go anyway'; the nudges name the roads' trainers (pure; no emulator)."""
from types import SimpleNamespace as NS

from knowledge import trainer_xp
from knowledge.beat_readiness import BEAT_LOSS_CAP, beat_for_map, beat_need, loss_wall
from memory.long_term import LongTermMemory


def team(*levels):
    return [NS(level=lv) for lv in levels]


def test_the_silph_floors_and_only_beat_areas_count_as_beats():
    assert beat_for_map((1, 53)) == "silph_co" and beat_for_map((1, 47)) == "silph_co"        # 7F, 1F
    assert beat_for_map((3, 4)) == ""                                                         # a town
    assert beat_for_map((1, 77)) != "elite_four"                                              # the League has its own, harder rule


def test_the_bar_goes_up_two_levels_a_loss_and_stops_at_the_cap():
    assert (beat_need("silph_co", 0).top, beat_need("silph_co", 1).top, beat_need("silph_co", 2).top) == (40, 42, 44)
    assert beat_need("silph_co", 99).top == 40 + BEAT_LOSS_CAP and beat_need("silph_co", 99).floor == 32 + BEAT_LOSS_CAP


def test_no_loss_no_wall_and_the_off_rule_disables_it():
    assert loss_wall("silph_co", team(35, 30, 26), 0) == ""
    assert loss_wall("silph_co", team(35, 30, 26), 3, rule="off") == ""
    assert loss_wall("elite_four", team(35), 2) == ""                                          # the League keeps its own rule


def test_after_a_loss_the_team_must_meet_the_raised_bar_every_call():
    party = team(35, 34, 33, 30, 27, 26)
    wall = loss_wall("silph_co", party, 1, trainer_hint="trainers pay more")
    assert wall.startswith("Not ready for quest('silph_co')") and "beaten inside it 1 whiteout" in wall and "L42" in wall and "trainers pay more" in wall
    assert "your best Pokémon is L35 (L42 recommended)" in wall                                # the scripted chain parses this to grind the ace
    assert "go anyway" not in wall
    assert loss_wall("silph_co", team(43, 37, 36, 35, 30, 29), 1) == ""                       # L40 + three at L30+: through


def test_losses_are_booked_per_beat(tmp_path):
    ltm = LongTermMemory(tmp_path / "p.json")
    assert ltm.beat_losses("silph_co") == 0
    assert ltm.add_beat_loss("silph_co") == 1 and ltm.add_beat_loss("silph_co") == 2
    assert ltm.beat_losses("silph_co") == 2 and ltm.beat_losses("rocket_hideout") == 0


def test_the_trainer_hint_names_the_roads_that_still_pay():
    left_all = lambda flag: False          # noqa: E731
    text = trainer_xp.hint(34, 4, left_all)
    assert "quest('sweep Routes 11-15, Fuchsia')" in text and "50 trainers left" in text and "Silph" not in text      # a road, never the dungeon with the rival in it
    assert trainer_xp.hint(34, 0, left_all) == ""                                              # nothing open yet
    done_all = lambda flag: True           # noqa: E731
    assert trainer_xp.hint(34, 5, done_all) == ""                                              # all beaten: no road left
    n, exp, hi = trainer_xp.remaining("Routes 11-15, Fuchsia", left_all)
    assert n == 50 and 60000 < exp < 70000 and hi >= 30
