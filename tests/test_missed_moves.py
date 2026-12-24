"""A move that does nothing says so, and "Best move" follows the live accuracy / evasion changes. Run 20261223-004824 lost to Koga that way: his Muk's evasion was at its maximum, half the moves
used on it did nothing, and every reply read "Used Strength"."""
from types import SimpleNamespace

import pytest

from game.constants import Addr
from game.state import GameContext, PokemonStatus
from knowledge.battle import battle_summary, no_damage_note, sure_hit_line
from knowledge.move_semantics import hit_chance, move_score, net_accuracy


def _mon(slot, name, sid, moves, hp=100, status="healthy", level=40, max_hp=100, pp=None):
    return PokemonStatus(slot=slot, level=level, current_hp=hp, max_hp=max_hp, status=status, species_id=sid, species_name=name, move_names=moves, pp=pp or [10] * len(moves))


def test_the_hit_chance_is_the_games_stage_table():
    assert hit_chance("Body Slam") == 1.0 and hit_chance("Body Slam", -6) == pytest.approx(0.33) and hit_chance("Body Slam", -1) == pytest.approx(0.75)
    assert hit_chance("Thunder", 6) == 1.0                                      # never above certain
    assert hit_chance("Swift", -6) == hit_chance("Vital Throw", -6) == 1.0       # these skip the roll
    assert net_accuracy({}, {"evasion": 6}) == -6 == net_accuracy({"accuracy": -4}, {"evasion": 5})
    assert net_accuracy({"accuracy": 2}, {"evasion": 1}) == 1 and net_accuracy({}, {}) == 0


def test_the_best_move_follows_the_foes_evasion():
    moves = ["Body Slam", "Swift"]
    assert move_score("Body Slam", acc_stage=-6) < move_score("Swift", acc_stage=-6) < move_score("Body Slam")
    plain = battle_summary(moves, "Muk", 1.0, [10, 10])
    assert "Best move: Body Slam" in plain and "to hit now" not in plain
    evasive = battle_summary(moves, "Muk", 1.0, [10, 10], acc_stage=-6)
    assert "Best move: Swift" in evasive and "about 100% to hit now" in evasive
    assert "Best move: Body Slam (no super effective option, about 33% to hit now)" in battle_summary(moves[:1], "Muk", 1.0, [10], acc_stage=-6)


def test_the_moves_that_never_miss_are_named_across_the_team():
    party = [_mon(0, "Snorlax", 143, ["Body Slam"]), _mon(1, "Raichu", 26, ["Shock Wave", "Thunderbolt"]), _mon(2, "Sandslash", 28, ["Swift"], hp=0)]
    line = sure_hit_line(["Body Slam"], [10], party, 0, ("POI",))
    assert "Shock Wave" in line and "slot 2" in line and "Thunderbolt" not in line and "Swift" not in line      # a fainted teammate cannot help
    assert sure_hit_line(["Body Slam"], [10], party, 0, ("GRD",)) == ""                                        # Electric does nothing to Ground
    assert sure_hit_line(["Swift"], [0], [], None) == ""                                                       # no PP
    assert sure_hit_line(["Swift"], [5], [], None) == "Never misses: Swift (yours)."


def test_the_note_gives_the_reason_it_can_know():
    assert no_damage_note("Strength", "Muk") == " It did NO damage: Strength missed, was blocked or failed."
    out = no_damage_note("Strength", "Muk", -6, sure_hits="Never misses: Swift (yours).")
    assert "about 33% to hit Muk now" in out and out.endswith("Never misses: Swift (yours).")
    assert "has no effect on Gengar" in no_damage_note("Strength", "Gengar", -6, immune=True)


# ── what use_move does with it ───────────────────────────────────────────────────────────────────────────
def _client(foe, *, ctx=GameContext.IN_BATTLE, stages=None, btype=0, party=(), ours=100):
    pytest.importorskip("openai")
    from agent.lm_studio_client import AgentClient
    c = AgentClient.__new__(AgentClient)
    c.mgba = SimpleNamespace(read32=lambda a: btype if a == Addr.BATTLE_TYPE_FLAGS else 0)
    c.reader = SimpleNamespace(read_enemy_lead=lambda: foe[0], detect_context=lambda: ctx, read_foe_battler=lambda: {"ability": 0}, read_party=lambda: list(party),
                               read_stat_stages=lambda b: (stages or ({}, {}))[b], read_active_battle_species=lambda: 143, read_active_battle_personality=lambda: 0, read_active_battle_hp=lambda: ours)
    c._active_moves_view = lambda: ([], ["Body Slam", "Swift"], [10, 10], None, 0)
    return c


def _muk(hp=130, **kw):
    return _mon(0, "Muk", 89, [], hp=hp, max_hp=130, **kw)


def test_an_attack_that_leaves_the_foes_hp_alone_is_reported():
    foe = [_muk()]
    c = _client(foe, stages=({}, {"evasion": 6}))
    before = c._foe_mark()
    note = c._no_effect_note("Body Slam", before)
    assert "NO damage" in note and "33% to hit Muk" in note and "Swift (yours)" in note
    foe[0] = _muk(hp=104)
    assert c._no_effect_note("Body Slam", before) == ""                         # it landed


def test_it_stays_silent_when_the_unchanged_hp_means_nothing():
    foe = [_muk()]
    c = _client(foe)
    before = c._foe_mark()
    for move in ("Growl", "Dig", "Solar Beam", "Counter", "Not A Move"):         # no damage meant, or it lands on a later turn
        assert c._no_effect_note(move, before) == "", move
    foe[0] = _mon(0, "Weezing", 110, [], hp=130, max_hp=130)                      # the trainer sent out another one
    assert c._no_effect_note("Body Slam", before) == ""
    assert _client([_muk()], ctx=GameContext.OVERWORLD)._no_effect_note("Body Slam", before) == ""      # the battle ended
    assert _client([_muk()], btype=Addr.BATTLE_TYPE_DOUBLE)._foe_mark() is None                          # it may have hit the other foe
    foe[0] = _muk(hp=1)
    assert c._no_effect_note("False Swipe", c._foe_mark()) == ""                 # never takes the last HP


def test_a_miss_on_the_turn_ours_faints_is_still_reported_without_its_own_moves():
    foe = [_muk()]
    c = _client(foe, ctx=GameContext.IN_MENU, stages=({}, {"evasion": 6}), ours=0, party=[_mon(0, "Snorlax", 143, ["Swift"], hp=0), _mon(1, "Raichu", 26, ["Shock Wave"])])
    note = c._no_effect_note("Body Slam", c._foe_mark())
    assert "NO damage" in note and "Shock Wave" in note and "Swift" not in note


def test_an_immune_foe_is_not_called_a_miss():
    foe = [_mon(0, "Gengar", 94, [])]
    c = _client(foe)
    assert "has no effect on Gengar" in c._no_effect_note("Body Slam", c._foe_mark())
