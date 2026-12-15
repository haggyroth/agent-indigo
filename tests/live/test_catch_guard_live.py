"""knowledge.catch_guard on the real ROM: the battle stats it reads are the game's, its damage ceiling holds, and use_move is refused on a Pokémon being caught."""
import json

from game.state import GameContext
from knowledge.catch_guard import max_damage
from knowledge.leafgreen_data import MOVE_POWER

ULTRA_BALL = 2


def _wild(live):
    """A wild battle handed over the way travel hands it over: the intro is still up and gBattleMons is not filled in."""
    live.load("post_hof_played")
    live.give_balls(ULTRA_BALL, 20)
    assert live.wild_battle()
    return live.r.read_enemy_lead()


def _at_the_menu(live):
    live.c._advance_dialog()
    _ids, names, pp = live.r.read_active_battle_moves()
    return [n for n, left in zip(names, pp) if n and left]


def test_the_battler_stats_match_the_game_and_bound_the_damage_dealt(live):
    _wild(live)
    moves = _at_the_menu(live)
    foe = live.r.read_enemy_lead()                                    # only now: during the intro the species reads as garbage
    user, theirs = live.r.read_battler(0), live.r.read_battler(1)
    lead = next(p for p in live.r.read_party() if p.species_id == user["species"])
    assert (theirs["species"], theirs["hp"], theirs["max_hp"], theirs["level"], theirs["personality"]) == (
        foe.species_id, foe.current_hp, foe.max_hp, foe.level, foe.personality)
    assert (user["level"], user["max_hp"], user["personality"]) == (lead.level, lead.max_hp, lead.personality)
    assert all(b[k] == 6 for b in (user, theirs) for k in ("attack_stage", "defense_stage", "sp_attack_stage", "sp_defense_stage"))

    user["types"], theirs["types"] = live.c._battle_types()
    user["hp_frac"] = 1.0
    checked = 0
    for move in moves:
        ceiling = max_damage(move, user, theirs, crit=True)
        if not ceiling or live.r.detect_context() != GameContext.IN_BATTLE:
            continue
        live.set_foe_hp(999)
        live.c._use_move(move)
        dealt = 999 - live.r.read_battler(1)["hp"]
        assert 0 <= dealt <= ceiling, (move, dealt, ceiling)
        checked += dealt > 0
    assert checked, moves


def test_use_move_is_refused_on_a_pokemon_a_ball_was_thrown_at(live):
    """Asked straight from the hand-off of a SECOND battle: until the intro has sent both out, gBattleMons still holds the last fight (here a foe with plenty of HP), and a guard
    judging by it let the attack through. It has to press through the intro first."""
    _wild(live)
    _at_the_menu(live)
    live.set_foe_hp(60000)                                            # what stays behind in gBattleMons
    live.c._flee_battle()
    live.c._advance_to_control(tries=12)
    assert live.wild_battle()
    foe = live.r.read_enemy_lead()                                    # the personality and HP are right even during the intro
    live.c._ball_thrown_at = foe.personality
    lethal = next(m for m in live.r.read_party()[0].move_names if MOVE_POWER.get(m, 0) >= 40)
    out = live.c._execute("use_move", json.dumps({"move": lethal}))
    assert "Refused" in out or "catch" in out.lower(), out
    assert live.r.read_enemy_lead().current_hp == foe.current_hp and live.r.detect_context() == GameContext.IN_BATTLE, out
