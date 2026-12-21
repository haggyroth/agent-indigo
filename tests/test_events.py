"""The game-event stream (#209): tool lines, snapshot-diff events, battle start/end, verbosity (no emulator)."""
import io
from types import SimpleNamespace as NS

import pytest

from agent import events
from game.constants import Addr
from game.state import GameContext, PokemonStatus


@pytest.fixture(autouse=True)
def _clean():
    events.reset()
    yield
    events.reset()


def mon(pid=1, species=1, name="Bulby", level=5, hp=20, mx=20, moves=("Tackle",)):
    return PokemonStatus(slot=0, level=level, current_hp=hp, max_hp=mx, status="healthy", species_id=species,
                         species_name=name, nickname=name, personality=pid, move_names=list(moves))


class FakeReader:
    def __init__(self, party, ctx=GameContext.OVERWORLD, badges=0, trainer=False, foe=None, outcome=0):
        self.party, self.ctx, self.bits, self.trainer, self.foe, self.outcome = party, ctx, badges, trainer, foe, outcome
        self.settled = True
        self.cb2 = 0
        self.client = NS(read32=self._read32, read8=lambda a: self.outcome if a == Addr.BATTLE_OUTCOME else 0)

    def _read32(self, a):
        if a == Addr.BATTLE_TYPE_FLAGS:
            return Addr.BATTLE_TYPE_TRAINER if self.trainer else 0
        if a == Addr.BATTLE_CTRL_FUNC:
            return Addr.CTRL_CHOOSE_ACTION if self.settled else 0
        if a == Addr.GMAIN_CALLBACK2:
            return self.cb2
        return 0

    def read_party(self): return self.party
    def detect_context(self): return self.ctx
    def read_badges(self): return bin(self.bits).count("1"), self.bits
    def read_enemy_lead(self): return self.foe
    def read_current_map(self): return (3, 19)


def texts(kind=None):
    return [e["text"] for e in events.recent(kind)]


def test_tool_line_has_compact_args_a_one_line_result_and_slow_timing():
    rec = events.tool("use_move", '{"move": "Tackle"}', "Used Tackle.\n [foe RATTATA 5/14]", 2.4)
    assert rec["text"] == "use_move(move='Tackle') → Used Tackle. [foe RATTATA 5/14]  (2.4s)"
    long = events.tool("go_to", '{"destination": "Pewter City", "force": false}', "x" * 400, 0.2)["text"]
    assert long.startswith("go_to(destination='Pewter City') → ") and long.endswith("…") and len(long) < 230
    assert events.tool("heal", "", "ok", 0.1)["text"] == "heal() → ok"
    assert events.tool("x", "{not json", "ok", 0)["text"].startswith("x({not json")


def test_party_changes_become_levelups_evolutions_faints_and_new_moves():
    r = FakeReader([mon(1, 4, "Charmander", 15), mon(2, 19, "Rattata", 5, hp=10)])
    events.observe(r)                                           # first snapshot: nothing to report
    assert events.recent() == []
    r.party = [mon(1, 5, "Charmeleon", 16, moves=("Scratch", "Ember")), mon(2, 19, "Rattata", 5, hp=0)]
    events.observe(r)
    assert texts("evolve") == ["Charmander evolved into Charmeleon!"]
    assert texts("level_up") == ["Charmeleon reached L16"]
    assert texts("faint") == ["Rattata fainted"]
    assert sorted(texts("learn_move")) == ["Charmeleon learned Ember", "Charmeleon learned Scratch"]


def test_reordering_the_party_is_not_an_event_and_garbage_frames_are_ignored():
    a, b = mon(1, 1, "A", 10), mon(2, 19, "B", 7)
    r = FakeReader([a, b])
    events.observe(r)
    r.party = [b, a]
    events.observe(r)
    assert events.recent() == []
    r.party = [mon(1, 600, "Glitch", 90, mx=0), b]              # a battle-load frame: not a real party
    events.observe(r)
    r.party = [mon(1, 1, "A", 11), b]                           # …and the next real read is a clean +1
    events.observe(r)
    assert texts("level_up") == ["A reached L11"] and texts("faint") == []


def test_new_badge_names_the_leader():
    r = FakeReader([mon()])
    events.observe(r)
    r.bits = 0b1
    events.observe(r)
    assert texts("badge") == ["Boulder Badge #1 — beat Brock!"]


def test_battle_start_and_end_are_classified_from_the_outcome_byte():
    foe = NS(species_id=19, species_name="RATTATA", level=4, current_hp=14, max_hp=14)
    r = FakeReader([mon()], ctx=GameContext.IN_BATTLE, foe=foe)
    events.observe(r)
    assert texts("battle_start") == ["wild RATTATA L4 @ Route 1"]
    r.ctx, r.outcome = GameContext.OVERWORLD, Addr.B_OUTCOME_RAN
    events.observe(r)
    assert texts("battle_end") == ["fled vs RATTATA L4"]
    for code, word in ((Addr.B_OUTCOME_WON, "won"), (Addr.B_OUTCOME_CAUGHT, "caught"), (Addr.B_OUTCOME_LOST, "lost")):
        events.reset()
        r.ctx, r.outcome = GameContext.IN_BATTLE, code
        events.observe(r)
        r.ctx = GameContext.OVERWORLD
        events.observe(r)
        assert texts("battle_end") == [f"{word} vs RATTATA L4"]


def test_a_faints_replacement_screen_does_not_end_the_battle_or_split_it_in_two():
    foe = NS(species_id=16, species_name="PIDGEY", level=3, current_hp=15, max_hp=15)
    r = FakeReader([mon(), mon(pid=2, name="Gusty", species=16)], ctx=GameContext.IN_BATTLE, foe=foe)
    events.observe(r)
    r.ctx, r.cb2 = GameContext.IN_MENU, Addr.CB2_PARTY_MENU          # the active mon fainted: the party screen's own callback, outcome still 0
    events.observe(r)
    assert texts("battle_end") == []
    r.ctx, r.cb2 = GameContext.IN_BATTLE, 0                          # the replacement is out and the fight goes on — no second "battle_start"
    events.observe(r)
    r.ctx, r.outcome = GameContext.OVERWORLD, Addr.B_OUTCOME_WON
    events.observe(r)
    assert texts("battle_start") == ["wild PIDGEY L3 @ Route 1"] and texts("battle_end") == ["won vs PIDGEY L3"]
    assert events.run_stats()["battles"] == {"won": 1}


def test_a_party_screen_after_the_battle_is_over_still_closes_it():
    foe = NS(species_id=16, species_name="PIDGEY", level=3, current_hp=15, max_hp=15)
    r = FakeReader([mon()], ctx=GameContext.IN_BATTLE, foe=foe)
    events.observe(r)
    r.ctx, r.cb2, r.outcome = GameContext.IN_MENU, Addr.CB2_PARTY_MENU, Addr.B_OUTCOME_WON       # won, and the Start menu's party screen is already open
    events.observe(r)
    assert texts("battle_end") == ["won vs PIDGEY L3"]


def test_a_wiped_party_is_a_loss_whatever_the_byte_says_and_trainers_are_labelled():
    foe = NS(species_id=74, species_name="GEODUDE", level=12, current_hp=30, max_hp=30)
    r = FakeReader([mon(hp=20)], ctx=GameContext.IN_BATTLE, foe=foe, trainer=True)
    events.observe(r)
    assert texts("battle_start") == ["trainer battle GEODUDE L12 @ Route 1"]
    r.party, r.ctx, r.outcome = [mon(hp=0)], GameContext.OVERWORLD, Addr.B_OUTCOME_WON
    events.observe(r)
    assert texts("battle_end") == ["lost vs GEODUDE L12"]


def test_observe_never_raises_and_tolerates_no_reader():
    events.observe(None)
    events.observe(NS())                                        # a reader missing every method


def test_verbosity_levels_and_escaping():
    pytest.importorskip("rich")
    from rich.console import Console
    buf = io.StringIO()
    con = Console(file=buf, force_terminal=False, width=200)
    events.configure(con, None, "quiet")
    events.emit("tool", "use_move(move='Tackle') → ok", major=False)
    events.emit("catch", "CAUGHT Rattata L4 [bold]odd[/] markup")
    out = buf.getvalue()
    assert "CAUGHT Rattata L4 [bold]odd[/] markup" in out and "use_move" not in out
    events.configure(con, None, "events")
    events.emit("tool", "heal() → ok", major=False)
    events.emit("note", "OBS: ...", debug=True)
    out = buf.getvalue()
    assert "heal() → ok" in out and "OBS: ..." not in out
    events.configure(con, None, "debug")
    events.emit("note", "OBS: ...", debug=True)
    assert "OBS: ..." in buf.getvalue()


def test_run_log_gets_a_structured_record():
    class RL:
        def __init__(self): self.rows = []
        def event(self, kind, **f): self.rows.append((kind, f))
    rl = RL()
    events.configure(None, rl, "events")
    events.emit("heal", "party healed")
    events.tool("heal", "{}", "ok", 0.1)                         # tool events keep their own richer record
    assert rl.rows == [("ev", {"ev": "heal", "text": "party healed"})]


def test_the_foe_is_only_announced_once_the_menu_is_up_and_an_unseen_battle_still_gets_an_end_line():
    stale = NS(species_id=10, species_name="CATERPIE", level=3, current_hp=0, max_hp=18)
    r = FakeReader([mon()], ctx=GameContext.IN_BATTLE, foe=stale)
    r.settled = False                                          # intro: the foe slot still holds the previous foe
    events.observe(r)
    assert events.recent("battle_start") == []
    r.foe = NS(species_id=13, species_name="WEEDLE", level=5, current_hp=20, max_hp=20)
    r.settled = True
    events.observe(r)
    assert texts("battle_start") == ["wild WEEDLE L5 @ Route 1"]
    events.reset()
    r2 = FakeReader([mon()], ctx=GameContext.IN_BATTLE, foe=stale)
    r2.settled = False
    events.observe(r2)
    r2.ctx, r2.outcome = GameContext.OVERWORLD, Addr.B_OUTCOME_RAN
    events.observe(r2)
    assert texts("battle_end") == ["wild battle fled"]


def test_run_stats_summarise_the_run_by_real_outcome():
    foe = NS(species_id=19, species_name="RATTATA", level=4, current_hp=14, max_hp=14)
    for code, trainer in ((Addr.B_OUTCOME_WON, False), (Addr.B_OUTCOME_WON, True), (Addr.B_OUTCOME_RAN, False),
                          (Addr.B_OUTCOME_CAUGHT, False)):
        r = FakeReader([mon()], ctx=GameContext.IN_BATTLE, foe=foe, outcome=code, trainer=trainer)
        events.observe(r)
        r.ctx = GameContext.OVERWORLD
        events.observe(r)
    events.emit("level_up", "x reached L6")
    events.emit("level_up", "x reached L7")
    events.emit("faint", "y fainted")
    s = events.run_stats()
    assert s["battles"] == {"won": 2, "fled": 1, "caught": 1} and s["trainer_wins"] == 1
    assert (s["level_ups"], s["faints"], s["blackouts"]) == (2, 1, 0)
    line = events.stats_line()
    assert "battles 4 (2 won, 1 fled, 1 caught)" in line and "level-ups 2" in line and "faints 1" in line
    events.configure(None, None)
    assert events.run_stats()["battles"] == {} and events.stats_line().startswith("badges 0 · battles 0")


def test_a_frame_with_impossible_moves_is_ignored_and_does_not_invent_a_move_later():
    """Watched runs logged `CHARMANDER learned move_4272`, `move_39052` … and then a false `learned Scratch`: a frame caught mid-update decodes garbage move ids. Such a frame is skipped like any
    other garbage frame, so the next good one is compared with the last good one."""
    good = mon(pid=7, species=4, name="CHARMANDER", level=9, moves=("Scratch", "Growl"))
    good.move_ids = [10, 45, 0, 0]
    half_updated = mon(pid=7, species=4, name="CHARMANDER", level=9, moves=("move_4272", "move_39052", "move_4238", "move_38985"))
    half_updated.move_ids = [4272, 39052, 4238, 38985]
    reader = FakeReader([good])
    events.observe(reader)
    reader.party = [half_updated]
    events.observe(reader)
    reader.party = [good]
    events.observe(reader)
    assert events.recent("learn_move") == []
    learned = mon(pid=7, species=4, name="CHARMANDER", level=9, moves=("Scratch", "Growl", "Ember"))
    learned.move_ids = [10, 45, 52, 0]
    reader.party = [learned]
    events.observe(reader)
    assert [e["move"] for e in events.recent("learn_move")] == ["Ember"]                 # a real learn still shows


def test_a_struct_that_failed_the_integrity_check_is_ignored():
    bad = mon(pid=3, name="X", level=12)
    bad.valid = False
    reader = FakeReader([mon(pid=3, name="X", level=11)])
    events.observe(reader)
    reader.party = [bad]
    events.observe(reader)
    assert events.recent("level_up") == []


def _earned(*ids):
    from knowledge.ra_set import ACHIEVEMENTS
    return {a[0]: ("yes" if a[0] in ids else "no") for a in ACHIEVEMENTS}


HUMBLE, LUCKED, STONE_GRAY = 34776, 34777, 34785          # 1, 5 and 10 points


def test_an_unlock_prints_the_trophy_line_with_its_description_points_and_running_total():
    pytest.importorskip("rich")
    from rich.console import Console
    buf = io.StringIO()
    events.configure(Console(file=buf, force_terminal=False, width=240), None, "events")
    events.announce_achievements(_earned())                                              # the first look is the baseline: silent
    assert buf.getvalue() == ""
    events.announce_achievements(_earned(HUMBLE))
    assert "🏆 Achievement Unlocked - 'Humble Beginnings' - Defeat your rival in Professor Oak's Lab. - 1 Point (1 Point Total)" in buf.getvalue()
    events.announce_achievements(_earned(HUMBLE))                                        # never repeated
    assert buf.getvalue().count("Humble Beginnings") == 1
    events.announce_achievements(_earned(HUMBLE, STONE_GRAY))
    assert "'A Stone Gray City'" in buf.getvalue() and "- 10 Points (11 Points Total)" in buf.getvalue()


def test_several_unlocks_at_once_keep_a_running_total_and_a_loaded_save_does_not_replay_its_history():
    events.announce_achievements(_earned(HUMBLE))                                        # baseline: a save that already had one
    assert events.recent("achievement") == []
    events.announce_achievements(_earned(HUMBLE, LUCKED, STONE_GRAY))
    got = events.recent("achievement")
    assert [(e["title"], e["points"], e["total"]) for e in got] == [("You Just Lucked Out!", 5, 6), ("A Stone Gray City", 10, 16)]


def test_the_achievement_baseline_resets_with_the_run():
    events.announce_achievements(_earned(HUMBLE))
    events.reset()
    events.announce_achievements(_earned())                                              # a new run: baseline again, no 'lost' lines and no crash
    events.announce_achievements(_earned(HUMBLE))
    assert [e["title"] for e in events.recent("achievement")] == ["Humble Beginnings"]


def test_the_unlock_goes_to_the_run_log():
    records = []
    events.configure(None, NS(event=lambda *a, **k: records.append((a, k))), "quiet")
    events.announce_achievements(_earned())
    events.announce_achievements(_earned(HUMBLE))
    assert records and records[0][1]["ev"] == "achievement" and records[0][1]["points"] == 1 and records[0][1]["total"] == 1


# ── blackouts: counted wherever the whiteout is seen, once ───────────────────────────────────────────
def test_a_lost_battle_is_a_blackout_even_when_main_loop_never_sees_the_wiped_party():
    """A loss inside a skill call (quest / grind): only the battle observer sees it. A chain run reported 7 blackouts for 57 lost League battles."""
    foe = NS(species_id=19, species_name="LORELEI", level=54, current_hp=100, max_hp=100)
    r = FakeReader([mon(hp=20)], ctx=GameContext.IN_BATTLE, foe=foe, trainer=True)
    events.observe(r)                                           # the fight starts
    r.party = [mon(hp=0)]
    r.ctx, r.outcome = GameContext.OVERWORLD, Addr.B_OUTCOME_LOST
    events.observe(r)
    assert texts("blackout") == ["BLACKOUT — lost to LORELEI L54"]
    assert events.run_stats()["blackouts"] == 1 and events.run_stats()["battles"] == {"lost": 1}


def test_a_loss_the_byte_reports_is_a_blackout_even_when_the_party_reads_healed():
    """The model's advance_dialog carried a whiteout through to the Center: the observer then read a HEALED party (3 of 6 losses in a watched run went uncounted)."""
    foe = NS(species_id=19, species_name="CHARIZARD", level=40, current_hp=100, max_hp=119)
    r = FakeReader([mon(hp=20)], ctx=GameContext.IN_BATTLE, foe=foe, trainer=True)
    events.observe(r)
    r.party = [mon(hp=20), mon(pid=2, hp=48)]                    # already healed / respawned: nobody reads 0 HP
    r.ctx, r.outcome = GameContext.OVERWORLD, Addr.B_OUTCOME_LOST
    events.observe(r)
    assert texts("blackout") == ["BLACKOUT — lost to CHARIZARD L40"]
    assert events.run_stats()["blackouts"] == 1 and events._S["last_battle"]["map"] == (3, 19)


def test_one_whiteout_seen_by_both_observers_is_counted_once():
    events.blackout("BLACKOUT — all party fainted")             # main's per-tick check
    foe = NS(species_id=19, species_name="RATTATA", level=4, current_hp=14, max_hp=14)
    r = FakeReader([mon(hp=0)], ctx=GameContext.IN_BATTLE, foe=foe)
    events.observe(r)
    r.ctx, r.outcome = GameContext.OVERWORLD, Addr.B_OUTCOME_LOST
    events.observe(r)                                           # the battle observer sees the same whiteout
    assert events.run_stats()["blackouts"] == 1


def test_a_second_whiteout_after_the_party_was_healed_counts_again():
    foe = NS(species_id=19, species_name="RATTATA", level=4, current_hp=14, max_hp=14)
    for _ in range(3):
        r = FakeReader([mon(hp=20)], ctx=GameContext.IN_BATTLE, foe=foe)
        events.observe(r)                                       # a healthy party is seen: re-armed
        r.party = [mon(hp=0)]
        r.ctx, r.outcome = GameContext.OVERWORLD, Addr.B_OUTCOME_LOST
        events.observe(r)
    assert events.run_stats()["blackouts"] == 3


def test_a_won_or_fled_battle_is_never_a_blackout():
    foe = NS(species_id=19, species_name="RATTATA", level=4, current_hp=14, max_hp=14)
    for code in (Addr.B_OUTCOME_WON, Addr.B_OUTCOME_RAN):
        r = FakeReader([mon(hp=3)], ctx=GameContext.IN_BATTLE, foe=foe, outcome=code)
        events.observe(r)
        r.ctx = GameContext.OVERWORLD
        events.observe(r)
    assert events.run_stats()["blackouts"] == 0
