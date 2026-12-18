"""The catch-rate calculator (knowledge/catch_calc.py) is Cmd_handleballthrow from the decomp, and the battle observation surfaces it like the damage numbers. No emulator."""
from types import SimpleNamespace

import pytest

from knowledge import catch_calc as c
from knowledge.catch_rates import CATCH_RATES

MEWTWO, SNORLAX, CATERPIE, ZUBAT, RATTATA = 150, 143, 10, 41, 19


def test_the_decomp_table_has_every_kanto_species_and_the_known_rates():
    assert all(sid in CATCH_RATES for sid in range(1, 152))
    assert (CATCH_RATES[MEWTWO], CATCH_RATES[SNORLAX], CATCH_RATES[CATERPIE]) == (3, 25, 255)
    assert all(3 <= r <= 255 for r in CATCH_RATES.values())


def test_odds_follow_the_games_integer_arithmetic():
    assert c.odds(255, 10, 20, 20) == 85                          # full HP: a third of the rate
    assert c.odds(45, 20, 50, 100) == 60                          # 45 × 2 = 90, × (300 − 100) / 300
    assert c.odds(45, 20, 50, 100, "asleep (2 turns)") == 120     # sleep / freeze double it
    assert c.odds(45, 20, 50, 100, "frozen") == 120
    assert c.odds(45, 20, 50, 100, "paralyzed") == 90             # poison / burn / paralysis: × 1.5
    assert c.odds(45, 20, 50, 100, "badly_poisoned") == 90
    assert c.odds(45, 20, 0, 100) == 0 and c.odds(45, 20, 5, 0) == 0   # nothing to catch / unreadable HP


def test_a_full_health_255_on_a_poke_ball_is_about_a_third():
    assert c.throw_chance(85) == pytest.approx(0.337, abs=0.001)


def test_odds_above_254_cannot_fail_and_254_nearly_cannot():
    assert c.throw_chance(255) == 1.0 and c.throw_chance(506) == 1.0
    assert 0.999 < c.throw_chance(254) < 1.0
    assert c.throw_chance(0) == 0.0


def test_chance_grows_with_a_better_ball_a_lower_hp_and_a_status():
    base = c.chance(SNORLAX, c.POKE_BALL, 100, 100)
    assert base < c.chance(SNORLAX, c.GREAT_BALL, 100, 100) < c.chance(SNORLAX, c.ULTRA_BALL, 100, 100)
    assert c.chance(SNORLAX, c.ULTRA_BALL, 10, 100) > c.chance(SNORLAX, c.ULTRA_BALL, 100, 100)
    assert c.chance(SNORLAX, c.ULTRA_BALL, 100, 100, "asleep (3 turns)") > c.chance(SNORLAX, c.ULTRA_BALL, 100, 100, "paralyzed") > c.chance(SNORLAX, c.ULTRA_BALL, 100, 100)


def test_the_master_ball_never_fails_and_a_legend_is_hopeless_without_it():
    assert c.chance(MEWTWO, 1, 100, 100) == 1.0
    assert 0 < c.chance(MEWTWO, c.ULTRA_BALL, 100, 100) < 0.01
    assert c.chance(999, c.ULTRA_BALL, 10, 10) is None            # unknown species


def test_the_conditional_balls():
    assert c.ball_bonus(c.NET_BALL, foe_types=("WAT",)) == 30 and c.ball_bonus(c.NET_BALL, foe_types=("NOR",)) == 10
    assert c.ball_bonus(c.NEST_BALL, foe_level=10) == 30 and c.ball_bonus(c.NEST_BALL, foe_level=35) == 10
    assert c.ball_bonus(c.NEST_BALL, foe_level=40) == 10
    assert c.ball_bonus(c.REPEAT_BALL, caught_before=True) == 30 and c.ball_bonus(c.REPEAT_BALL) == 10
    assert c.ball_bonus(c.TIMER_BALL, turns=3) == 13 and c.ball_bonus(c.TIMER_BALL, turns=99) == 40
    assert c.ball_bonus(c.DIVE_BALL) == 10 and c.ball_bonus(c.DIVE_BALL, underwater=True) == 35
    assert (c.ball_bonus(c.POKE_BALL), c.ball_bonus(c.GREAT_BALL), c.ball_bonus(c.ULTRA_BALL)) == (10, 15, 20)


def test_the_report_names_each_ball_the_best_one_and_what_would_lift_it():
    text = c.report("Snorlax", SNORLAX, 30, 160, 160, "healthy", {2: 10, 3: 5, 4: 20}, default_ball=4)
    assert "CATCH ODDS per throw — Snorlax L30 (catch rate 25), 160/160 HP, no status" in text
    assert "Ultra Ball 7% (10 left)" in text and "Poké Ball 3% (20 left)" in text
    assert "Best non-Master: Ultra Ball, ~14 throws." in text
    assert "catch(ball='Ultra Ball')" in text                      # a bare catch() throws the first ball in the pocket
    assert "if it is put to sleep" in text and "at 1 HP" in text


def test_no_advice_when_the_default_ball_is_already_the_best_or_a_sure_thing():
    text = c.report("Zubat", ZUBAT, 8, 1, 24, "healthy", {4: 3}, default_ball=4)
    assert "Poké Ball 100% (3 left)" in text and "catch(ball=" not in text and "Best non-Master" not in text and "rises" not in text
    asleep = c.report("Snorlax", SNORLAX, 30, 160, 160, "asleep (2 turns)", {2: 4}, default_ball=2)
    assert "asleep:" in asleep and "if it is put to sleep" not in asleep


def test_the_master_ball_is_listed_first_but_not_called_the_best_throw():
    text = c.report("Mewtwo", MEWTWO, 70, 100, 100, "healthy", {1: 1, 2: 20}, default_ball=2)
    assert "Master Ball 100% (1 left), Ultra Ball <1% (20 left)" in text
    assert "Best non-Master: Ultra Ball" in text


def test_nothing_to_say_without_balls_a_known_species_or_a_live_foe():
    assert c.report("Zubat", ZUBAT, 8, 12, 24, "healthy", {}) == ""
    assert c.report("Zubat", ZUBAT, 8, 12, 24, "healthy", {4: 0}) == ""
    assert c.report("Glitch", 999, 8, 12, 24, "healthy", {4: 3}) == ""
    assert c.report("Zubat", ZUBAT, 8, 0, 24, "healthy", {4: 3}) == ""


# ── the battle observation ───────────────────────────────────────────────────────────────────────────────────────────
pytest.importorskip("openai")
from agent.observation import Tick, _battle                       # noqa: E402
from game.state import PokemonStatus                               # noqa: E402
from knowledge.catch_policy import Verdict                          # noqa: E402


class _Reader:
    def __init__(self, foe_id=ZUBAT, flags=0, balls=None, hp=12, status="healthy"):
        self.client = SimpleNamespace(read32=lambda a: flags, read8=lambda a: 0)
        self.foe = PokemonStatus(slot=0, level=8, current_hp=hp, max_hp=24, status=status, species_id=foe_id, species_name="ZUBAT")
        self.balls = {4: 12, 3: 3} if balls is None else balls

    def read_active_battle_species(self): return 16
    def read_active_battle_usable_pp(self): return [0] * 4, ["Gust", "", "", ""], [20, 0, 0, 0], None, 0
    def read_enemy_lead(self): return self.foe
    def read_foe_battler(self): return {"moves": ("Supersonic",), "attack": 20, "sp_attack": 20, "speed": 30, "ability": 0}
    def read_items_pocket(self): return []
    def read_battle_volatiles(self, _b=0): return {}
    def read_dex_owned(self, _sid): return False
    def read_stored_species(self): return set()
    def read_bag(self): return dict(self.balls)
    def read_balls_pocket(self): return [(4, 12), (3, 3)]


def _tick(reader, trainer=False):
    pid = PokemonStatus(slot=0, level=10, current_hp=30, max_hp=30, status="healthy", species_id=16, species_name="PIDGEY",
                        move_names=["Gust", "", "", ""], pp=[20, 0, 0, 0], stats=(30, 12, 12, 12, 12, 12))
    run = SimpleNamespace(current_enemy="ZUBAT", battle_is_trainer=trainer, battle_started=True)
    return Tick(state=SimpleNamespace(party=[pid]), diff=None, in_battle=True, run=run, reader=reader, tilemap=None,
                ltm=SimpleNamespace(data={}), stm=SimpleNamespace(action_history=[]), map_key=(0, 0))


def _text(reader, monkeypatch, worth=True, trainer=False):
    monkeypatch.setattr("agent.observation.catch_evaluate", lambda *a, **k: Verdict(worth, "a test verdict"))
    return " | ".join(_battle(_tick(reader, trainer)))


def test_a_wild_foe_worth_a_ball_gets_the_odds_line(monkeypatch):
    text = _text(_Reader(), monkeypatch)
    assert "CATCH ODDS per throw — Zubat L8 (catch rate 255), 12/24 HP, no status: Great Ball 100% (3 left), Poké Ball 78% (12 left)" in text
    assert "catch(ball='Great Ball')" in text


def test_the_odds_follow_the_foes_hp_and_status(monkeypatch):
    awake = _text(_Reader(hp=24, balls={4: 5}), monkeypatch)
    asleep = _text(_Reader(hp=24, status="asleep (3 turns)", balls={4: 5}), monkeypatch)
    assert "24/24 HP, no status: Poké Ball 34% (5 left)" in awake                   # a full-health 255 is a third
    assert "24/24 HP, asleep: Poké Ball 78% (5 left)" in asleep                     # sleep doubles the odds (85 → 170)


def test_no_odds_line_for_a_foe_not_worth_a_ball_a_trainer_a_ghost_or_no_balls(monkeypatch):
    assert "CATCH ODDS" not in _text(_Reader(), monkeypatch, worth=False)
    assert "CATCH ODDS" not in _text(_Reader(), monkeypatch, trainer=True)
    assert "CATCH ODDS" not in _text(_Reader(flags=0x8000), monkeypatch)             # the Pokémon Tower ghost dodges every ball
    assert "CATCH ODDS" not in _text(_Reader(balls={}), monkeypatch)


def test_a_catch_under_way_keeps_its_odds_even_when_the_verdict_says_skip(monkeypatch):
    monkeypatch.setattr("agent.observation.catch_evaluate", lambda *a, **k: Verdict(False, "weak line"))
    t = _tick(_Reader())
    t.ball_thrown_at = t.reader.foe.personality or 1
    t.reader.foe.personality = t.ball_thrown_at
    assert "CATCH ODDS" in " | ".join(_battle(t))
