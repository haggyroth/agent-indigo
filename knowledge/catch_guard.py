"""Would this move lose a Pokémon that is being caught?  (Pure: Gen III damage from the numbers the caller reads.)

The catching advice alone did not hold: a watched run knocked Zapdos out with Thunder Shock and Pound, and after a failed ball
went back to attacking until the target fainted. So ``use_move`` refuses a move that could faint a catch target. It never picks a
move: the model still chooses, from what is left.

A *target* is one of:

* ``one_shot``  a Snorlax / legendary (or another one-off static) that is not in the Pokédex;
* ``shiny``     a shiny wild Pokémon;
* ``roamer``    the roaming legendary beast;
* ``catching``  any wild Pokémon a ball has already been thrown at, while balls remain.

The first three are *strict*: the estimate includes a critical hit.
"""
from __future__ import annotations

STRICT = frozenset({"one_shot", "shiny", "roamer"})
_PHYSICAL = frozenset({"NOR", "FIG", "FLY", "POI", "GRD", "ROC", "BUG", "GHO", "STL"})
_PINCH_TYPES = frozenset({"GRS", "FIR", "WAT", "BUG"})            # Overgrow / Blaze / Torrent / Swarm at low HP
# gStatStageRatios (pokefirered), stage 0..12 with 6 neutral
_STAGES = ((10, 40), (10, 35), (10, 30), (10, 25), (10, 20), (10, 15), (10, 10), (15, 10), (20, 10), (25, 10), (30, 10), (35, 10), (40, 10))
# power ceilings for moves whose strength is rolled or depends on something not read here
_CEILING = {"MAGNITUDE": 150, "PRESENT": 120, "LOW_KICK": 120, "RETURN": 102, "FRUSTRATION": 102}
_ABILITY_DOUBLE = frozenset({37, 74})                             # Huge Power, Pure Power
_ABILITY_HALF_MORE = frozenset({55, 62})                          # Hustle, Guts

_REACTIVE = frozenset({"COUNTER", "MIRROR_COAT", "BIDE"})
_ENDS_BATTLE = frozenset({"ROAR", "TELEPORT"})
_RESIDUAL = frozenset({"POISON", "TOXIC", "WILL_O_WISP", "LEECH_SEED", "PERISH_SONG", "NIGHTMARE", "SANDSTORM", "HAIL"})


def _staged(stat: int, stage: int, *, crit: bool, attacking: bool) -> int:
    stage = max(0, min(12, stage))
    if crit:                                                      # a crit ignores the attacker's drops and the defender's boosts
        stage = max(stage, 6) if attacking else min(stage, 6)
    num, den = _STAGES[stage]
    return max(1, stat * num // den)


def max_damage(move: str, user: dict, foe: dict, *, crit: bool = False, hidden_power: tuple | None = None) -> int:
    """The most this hit can take off `foe` (the top damage roll; with `crit`, a critical hit).

    `user`: level, attack, sp_attack, attack_stage, sp_attack_stage, types, hp_frac, ability.
    `foe`:  defense, sp_defense, defense_stage, sp_defense_stage, types, hp, max_hp.
    Unknown foe types are treated as weak to the move."""
    from knowledge.battle import effectiveness_vs
    from knowledge.leafgreen_data import MOVE_FX, MOVE_POWER, MOVE_TYPE
    from knowledge.move_semantics import _flail_power

    fx = (MOVE_FX.get(move) or ("",))[0]
    power = float(MOVE_POWER.get(move) or 0)
    mtype = MOVE_TYPE.get(move, "")
    level = user.get("level") or 50
    if fx == "HIDDEN_POWER":
        mtype, power = (hidden_power[0], float(hidden_power[1])) if hidden_power else ("", 70.0)
    foe_types = tuple(foe.get("types") or ())
    eff = (effectiveness_vs(mtype, foe_types) if mtype else 2.0) if foe_types else 2.0
    if eff == 0:
        return 0
    if fx == "FALSE_SWIPE" or fx == "ENDEAVOR":
        return 0
    if fx == "OHKO":
        return max(foe.get("max_hp", 0), foe.get("hp", 0))
    if fx == "LEVEL_DAMAGE":
        return level
    if fx == "PSYWAVE":
        return level * 3 // 2
    if fx == "DRAGON_RAGE":
        return 40
    if fx == "SONICBOOM":
        return 20
    if fx == "SUPER_FANG":
        return max(1, foe.get("hp", 0) // 2)                      # only takes the last point
    if fx in _CEILING:
        power = float(_CEILING[fx])
    elif fx == "FLAIL":
        power = float(_flail_power(user.get("hp_frac", 1.0)))
    elif fx == "ERUPTION":
        power = max(1.0, 150 * user.get("hp_frac", 1.0))
    elif fx == "MULTI_HIT":
        power = power * 5 / 3                                     # the table holds three hits; five is the ceiling
    elif fx == "TRIPLE_KICK":
        power = power * 6                                         # 10 + 20 + 30
    elif fx == "BEAT_UP":
        power = power * 6
    elif fx in ("REVENGE", "SMELLINGSALT", "FACADE", "WEATHER_BALL"):
        power *= 2                                                # doubles in the right situation
    if power <= 0:
        return 0
    physical = mtype in _PHYSICAL or not mtype
    attack = user.get("attack" if physical else "sp_attack", 0) * 11 // 10      # the badge boost
    ability = user.get("ability", 0)
    if physical and ability in _ABILITY_DOUBLE:
        attack *= 2
    elif physical and ability in _ABILITY_HALF_MORE:
        attack = attack * 3 // 2
    attack = _staged(attack, user.get("attack_stage" if physical else "sp_attack_stage", 6), crit=crit, attacking=True)
    defense = _staged(foe.get("defense" if physical else "sp_defense", 0) or 1, foe.get("defense_stage" if physical else "sp_defense_stage", 6),
                      crit=crit, attacking=False)
    if fx == "EXPLOSION":
        defense = max(1, defense // 2)
    if user.get("hp_frac", 1.0) <= 1 / 3 and mtype in _PINCH_TYPES and mtype in tuple(user.get("types") or ()):
        power *= 1.5
    damage = int(attack * power) * (2 * level // 5 + 2) // defense // 50 + 2
    if crit:
        damage *= 2
    if mtype and mtype in tuple(user.get("types") or ()):
        damage = damage * 15 // 10
    return max(1, int(damage * eff))


def loses_target(move: str, user: dict, foe: dict, kind: str, *, hidden_power: tuple | None = None) -> str:
    """Why `move` could lose a target of `kind`, or '' when it cannot."""
    from knowledge.leafgreen_data import MOVE_FX, MOVE_POWER

    fx = (MOVE_FX.get(move) or ("",))[0]
    strict = kind in STRICT
    hp, max_hp = foe.get("hp", 0), foe.get("max_hp", 0)
    if fx in _ENDS_BATTLE:
        return "it ends the battle"
    if fx in _REACTIVE:
        return "the damage it hits back with cannot be predicted"
    ghost_curse = fx == "CURSE" and "GHO" in tuple(user.get("types") or ())
    if fx in _RESIDUAL or ghost_curse:
        if strict or hp <= max_hp // 4:
            return "its damage every turn would faint it"
        return ""
    if not MOVE_POWER.get(move) and fx not in ("OHKO", "HIDDEN_POWER"):
        return ""                                                 # a status move
    damage = max_damage(move, user, foe, crit=strict, hidden_power=hidden_power)
    if fx == "TRAP" and damage:
        damage += 5 * max(1, max_hp // 16)                        # it keeps hurting for up to five turns
    if damage >= hp:
        return f"up to ~{damage} damage{' on a critical hit' if strict else ''} against {hp} HP"
    return ""


def split_moves(move_names, pp, user: dict, foe: dict, kind: str, *, hidden_power: tuple | None = None) -> tuple[list[str], list[str]]:
    """(moves with PP that cannot lose the target, moves with PP that could)."""
    safe, risky = [], []
    for name, left in zip(move_names, pp):
        if not name or not left:
            continue
        (risky if loses_target(name, user, foe, kind, hidden_power=hidden_power) else safe).append(name)
    return safe, risky


def target_kind(species_id: int, map_key, *, shiny: bool, roamer: bool, owned, thrown: bool, balls: int) -> str:
    """Why this wild foe must not be knocked out ('' = it may be). `owned` = already in the Pokédex (None = unknown, treated
    as not), `thrown` = a ball has been thrown at this very one."""
    from knowledge.one_shot import is_one_shot
    if shiny:
        return "shiny"
    if roamer:
        return "roamer"
    if owned is not True and is_one_shot(species_id, map_key):
        return "one_shot"
    return "catching" if thrown and balls else ""


def why_protected(kind: str, name: str) -> str:
    return {
        "one_shot": f"{name} appears once: knocked out, it is gone for good and the Pokédex cannot be completed without it.",
        "shiny": f"This {name} is SHINY (1 in 8192).",
        "roamer": f"{name} is the roaming beast: one faint and it is gone for good.",
        "catching": f"You are catching this {name} (you already threw a ball at it).",
    }.get(kind, "")


def refusal(move: str, reason: str, kind: str, name: str, safe: list[str], balls: int) -> str:
    """What `use_move` answers instead of using a move that could lose the target."""
    text = f"Refused: {move} could lose the {name} ({reason}). {why_protected(kind, name)}"
    if balls:
        text += f" Throw a ball: catch() ({balls} left)."
        if safe:
            text += f" To weaken or slow it first, these cannot faint it: {', '.join(safe)}."
        else:
            text += " None of this Pokémon's moves are safe at its HP now, so just keep throwing (or switch_pokemon to a weaker one)."
    else:
        text += " You have no Poké Balls"
        text += f"; safe moves: {', '.join(safe)}." if safe else "."
        text += f" If you mean to use it anyway, call use_move('{move}') again."
    if kind == "catching":
        text += " If you have given up on catching it, flee_battle()."
    return text


def observation_line(kind: str, name: str, safe: list[str], risky: list[str]) -> str:
    """The battle observation's replacement for 'Best move' while a target is being caught."""
    text = f"CATCHING {name}: "
    text += f"use_move refuses {', '.join(risky)} (could lose it). " if risky else "no move of yours can faint it from here. "
    if kind == "catching" and safe:
        text += "A critical hit (about 1 in 16) still can. "                # this kind of guard leaves it out on purpose (loses_target)
    text += f"Safe to use: {', '.join(safe)}." if safe else "Nothing left that is safe to attack with: throw balls (catch)."
    return text
