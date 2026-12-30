"""Team-balance rules (pure): nobody trails the top level by more than BALANCE_GAP levels."""
from game.state import can_battle

BALANCE_GAP = 7         # max levels between the highest and the lowest party member (a gym team of L40/L7s loses)


def min_level_for(top: int) -> int:
    """Lowest acceptable level when the top party level is `top` (top - BALANCE_GAP)."""
    return max(1, top - BALANCE_GAP)


def find_member(party, query: str):
    """The party member named by `query` — a 1-based slot, a nickname or a species (case-insensitive) — or None."""
    q = str(query).strip().lower()
    if q.isdigit():
        return party[int(q) - 1] if 1 <= int(q) <= len(party) else None
    return (next((p for p in party if (p.nickname or "").lower() == q), None)
            or next((p for p in party if (p.species_name or "").lower() == q), None))


def next_evolution_level(species_id: int) -> int | None:
    """The level at which species `species_id` next evolves by levelling (None: it does not, or it takes a stone or a trade)."""
    from knowledge.dex_sources import EVOLVES_FROM
    from knowledge.national_sources import NATIONAL_EVOLUTIONS
    levels = [int(how.split()[1]) for table in (EVOLVES_FROM, NATIONAL_EVOLUTIONS) for _evo, (pre, how) in table.items()
              if pre == species_id and how.startswith("level ") and how.split()[1].isdigit()]
    return min(levels, default=None)


def grind_floor(top: int, gym_target: int | None = None, balance: bool = True) -> int:
    """The level every Pokémon should reach in ONE grind session, fixed when the session starts. It must not
    follow the ace's level (a moving target is how a 300-minute grind never finished): top − BALANCE_GAP,
    capped at the next gym's recommended level when that is lower (nobody needs to be stronger than the gym
    asks). In target-level mode `top` is the level being ground to."""
    floor = min_level_for(top)
    if balance and gym_target:
        floor = min(floor, max(1, gym_target))
    return floor


def rematch_floor(levels, need: int) -> int:
    """The lowest level L such that lifting everybody under L up to it brings the team's level total to `need` — what grind() must aim at when challenge_leader() asks for that
    total before a rematch. 0 when the total is there already."""
    if not levels or sum(levels) >= need:
        return 0
    return next((lv for lv in range(min(levels) + 1, 101) if sum(max(lv, x) for x in levels) >= need), 100)


def ace_index(party) -> int | None:
    """Index of the highest-level living member (the 'ace': first on ties), or None."""
    alive = [(p.level, -i) for i, p in enumerate(party) if can_battle(p)]
    return -max(alive)[1] if alive else None


def ace_runaway(start_levels: dict, party, battles: int, min_battles: int = 20, ace_gain: int = 3) -> str:
    """'' normally; else why a balance session should stop: after `min_battles` fights the ace has gained
    `ace_gain`+ levels while the weakest member that started under the floor has gained at most one — the
    grind is feeding the ace, not the team. `start_levels` is {species_id: level at session start}."""
    if battles < min_battles or len(party) < 2:
        return ""
    ace = ace_index(party)
    if ace is None:
        return ""
    gains = {p.species_id: p.level - start_levels.get(p.species_id, p.level) for p in party}
    low_id = min(start_levels, key=lambda sid: start_levels[sid], default=None)
    a_gain = gains.get(party[ace].species_id, 0)
    if low_id is not None and low_id != party[ace].species_id and a_gain >= ace_gain and gains.get(low_id, 0) <= 1:
        return (f"after {battles} battles the ace gained {a_gain} levels but the lowest member only "
                f"{gains.get(low_id, 0)} — the fights are feeding the ace")
    return ""


def lagging_mons(party, floor: int | None = None) -> list:
    """[(index, mon)] of members below the balance floor, lowest level first. FAINTED members count: a team
    whose trainees are all knocked out is not balanced, it is just waiting for a heal (a fainted-excluded
    check used to report "Party balanced" for L7/L6/L5 beside an L38 ace). A party of fewer than two has
    nothing to balance."""
    if len(party) < 2:
        return []
    need = floor if floor is not None else min_level_for(max(p.level for p in party))
    lag = [(i, p) for i, p in enumerate(party) if p.level < need and not getattr(p, "is_egg", False)]      # an Egg cannot be trained
    return sorted(lag, key=lambda ip: (ip[1].level, ip[0]))


def matchup_tier(mon, foe_types) -> int:
    """How `mon` is placed against a foe of `foe_types` (3-letter codes), lower is better: 0 has a super-effective attack and takes no double damage from the foe's own types,
    1 an ordinary matchup, 2 its attacks are resisted or the foe's types hit it super-effectively, 3 nothing it has can damage the foe. 1 when the foe's types are unknown."""
    if not foe_types:
        return 1
    from knowledge.leafgreen_data import MOVE_POWER, MOVE_TYPE, POKEMON_TYPES
    from knowledge.type_chart import get_effectiveness

    def against(attack, defender) -> float:
        out = 1.0
        for t in defender:
            out *= get_effectiveness(attack, t)
        return out

    pps = getattr(mon, "pp", None) or []
    hits = [against(MOVE_TYPE[m], foe_types) for i, m in enumerate(getattr(mon, "move_names", None) or [])
            if m and m in MOVE_TYPE and MOVE_POWER.get(m, 0) > 0 and (i >= len(pps) or pps[i] > 0)]
    best = max(hits, default=0.0)
    if best == 0:
        return 3
    mine = POKEMON_TYPES.get((getattr(mon, "species_name", "") or "").upper().strip(), ())
    weak = bool(mine) and any(against(t, mine) > 1 for t in foe_types)
    if best < 1 or weak:
        return 2
    return 0 if best > 1 else 1


def pick_finisher(party, trainee_idx: int, foe_level: int = 0, bench=(), foe_types=()):
    """Index of the teammate who finishes a training fight once the trainee has been tagged out: healthy
    (>= 40% HP), not the trainee, and CAPABLE (level >= the foe's). Among the capable ones the best type matchup against
    `foe_types` wins (matchup_tier), then the LOWEST level, so the finishing XP rotates through the whole team instead of
    always feeding the ace; with no capable teammate it is the strongest healthy one that is not badly matched. None when nobody is fit."""
    fit = [(i, q) for i, q in enumerate(party)
           if i != trainee_idx and q.max_hp and can_battle(q) and q.current_hp / q.max_hp >= 0.4]
    if not fit:
        return None
    benched = set(bench)
    if benched:            # keep the ace out of balance-mode fights unless nobody else is fit to finish
        rest = [(i, q) for i, q in fit if i not in benched]
        if rest:
            fit = rest
    capable = [(i, q) for i, q in fit if q.level >= foe_level]
    if capable:
        return min(capable, key=lambda iq: (matchup_tier(iq[1], foe_types), iq[1].level, iq[0]))[0]
    return min(fit, key=lambda iq: (matchup_tier(iq[1], foe_types) >= 2, -iq[1].level, iq[0]))[0]


# ── PP awareness ────────────────────────────────────────────────────────────────
def attack_pp(mon) -> int:
    """Total PP left across `mon`'s DAMAGING moves (a status move like Growl/Harden never counts: a
    mon that only has those cannot make progress in a fight, however much PP they have)."""
    from knowledge.leafgreen_data import MOVE_POWER
    names = getattr(mon, "move_names", None) or []
    pps = getattr(mon, "pp", None) or []
    return sum(p for n, p in zip(names, pps) if n and p > 0 and MOVE_POWER.get(n, 0) > 0)


def can_attack(mon) -> bool:
    """True if `mon` has at least one damaging move with PP left."""
    return attack_pp(mon) > 0


def out_of_attacks(mon) -> bool:
    """True if `mon` knows a damaging move and has PP left in none of them (one that never had an attack is not "out")."""
    from knowledge.leafgreen_data import MOVE_POWER
    return not can_attack(mon) and any(MOVE_POWER.get(n, 0) > 0 for n in getattr(mon, "move_names", None) or [])


def healthy_enough(mon, floor: float = 0.35) -> bool:
    return bool(mon.max_hp) and can_battle(mon) and mon.current_hp / mon.max_hp >= floor


def party_needs_restock(party, hp_floor: float = 0.35, pp_floor: int = 2) -> str:
    """'' if the team can keep fighting, else why not. The CLOSER is the strongest healthy mon that
    can still attack; it must have more than `pp_floor` attack PP, or the next wild fight can end
    in a spam-the-status-move stalemate. Two fainted (or half the team) is reason enough too: nobody is left to
    finish a fight for the trainee, and a watched grind lost three while the closer looked fine."""
    alive = [p for p in party if healthy_enough(p, hp_floor)]
    if not alive:
        return "everyone is hurt"
    down = sum(1 for p in party if p.max_hp and not p.current_hp)
    if down >= 2 or (down and down * 2 >= len(party)):
        return f"{down} Pokémon have fainted"
    strikers = [p for p in alive if can_attack(p)]
    if not strikers:
        return "no healthy Pokémon has attacking PP left"
    best = max(strikers, key=lambda p: (p.level, attack_pp(p)))
    if attack_pp(best) <= pp_floor:
        return f"{best.species_name or 'your best attacker'} is nearly out of attack PP"
    return ""


LOW_HP_SWITCH = 0.35        # an active Pokémon at or below this share of its HP is about to faint


def low_hp_switch_hint(party, active_idx: int, cur: int, mx: int, foe_level: int = 0, foe_types=()) -> str:
    """'' normally; when the ACTIVE Pokémon is nearly out and a fit teammate exists, a warning naming the switch. A weak trainee
    (a fresh L3 catch) loses these exchanges every time and a model that keeps attacking just feeds the foe a free faint."""
    if not mx or cur <= 0 or cur / mx > LOW_HP_SWITCH or not 0 <= active_idx < len(party):
        return ""
    pick = pick_finisher(party, active_idx, foe_level, foe_types=foe_types)
    if pick is None:
        return ""
    me, mate = party[active_idx], party[pick]
    return (f"⚠ {me.nickname or me.species_name} is at {cur}/{mx} HP and the next hit may faint it (no XP and a Center trip): "
            f"switch_pokemon('{mate.nickname or mate.species_name}') now, or use a Potion.")


TRAINEE_SLACK = 4        # a trainee may face a foe up to this many levels above its own


def pick_shift_trainee(party, active_idx: int, foe_levels_left=()):
    """Index of the teammate to send in on a FREE switch (Battle Style SHIFT) so the ace stops taking every trainer's XP, or None to leave it.
    Only when the Pokémon on the field is NOT itself lagging (it is the ace or close), and a lagging teammate (> BALANCE_GAP under the top)
    is healthy (>= 60% HP) and not outclassed by the trainer's remaining Pokémon (its level + TRAINEE_SLACK >= the highest left). The
    strongest such teammate is picked: the likeliest to win. Pure."""
    if not 0 <= active_idx < len(party):
        return None
    lag = {i for i, _p in lagging_mons(party)}
    if active_idx in lag:
        return None
    toughest = max(foe_levels_left, default=0)
    fit = [(i, p) for i, p in enumerate(party)
           if i in lag and p.max_hp and p.current_hp > 0 and p.current_hp / p.max_hp >= 0.6 and p.level + TRAINEE_SLACK >= toughest]
    return max(fit, key=lambda ip: (ip[1].level, -ip[0]))[0] if fit else None


TRAVEL_BAND = 12             # a Pokémon this close to the top level (or closer) is fine to lead the ordinary fights; further behind it is "lagging" and grind() trains it
LEAD_HP = 0.5                # …and healthy enough to start a fight


def _can_lead(p) -> bool:
    return bool(getattr(p, "max_hp", 0)) and can_battle(p) and p.current_hp / p.max_hp >= LEAD_HP and can_attack(p)


def travel_lead(party) -> int | None:
    """Slot of the Pokémon that should LEAD outside the boss fights: the LOWEST-level healthy attacker within TRAVEL_BAND of the top level. A kill's XP is the same whoever lands it, so leading with
    the lower level levels the team evenly; the ace was in front of every encounter after each grind() (it kept a lead of ~8 levels that equal XP shares could never close). When nobody else is
    close enough or healthy, the strongest leads. None when nobody can fight. A tie keeps the earlier slot."""
    able = [(i, p) for i, p in enumerate(party) if _can_lead(p)]
    if not able:
        return None
    top = max(p.level for p in party)
    close = [(i, p) for i, p in able if p.level >= top - TRAVEL_BAND]
    pool = close or able
    return min(pool, key=lambda ip: (ip[1].level, ip[0]))[0]


def boss_lead(party) -> int | None:
    """Slot of the Pokémon that should lead a gym leader / Elite Four / Champion fight: the highest-level healthy attacker (a tie keeps the earlier slot). None when nobody can fight."""
    able = [(i, p) for i, p in enumerate(party) if _can_lead(p)]
    return max(able, key=lambda ip: (ip[1].level, -ip[0]))[0] if able else None


def story_boss_lead(party, boss: str, player_starter: str = "") -> int | None:
    """Slot of the Pokémon that should lead a STORY boss that is not a Gym Leader (the rival at Silph Co., Giovanni: knowledge.story_bosses): the healthy attacker whose moves hit its party hardest
    and who takes least from its types (the foes' own types stand in for their moves), among the Pokémon within 10 levels of the top — the L26 Beedrill `travel_lead` had in front must not
    meet an L37 Pidgeot. Falls back to `boss_lead` for an unknown boss."""
    from game.constants import SPECIES_NAMES
    from knowledge.story_bosses import boss_team
    from knowledge.team import _attack_mult, _damaging_move_types, _types
    ids = {name: sid for sid, name in SPECIES_NAMES.items()}
    foes = [ids[n] for n, _l in boss_team(boss, player_starter) if n in ids]
    able = [(i, p) for i, p in enumerate(party) if _can_lead(p)]
    if not able:
        return None
    if not foes:
        return boss_lead(party)
    top = max(p.level for _i, p in able)
    near = [(i, p) for i, p in able if p.level >= top - 10] or able
    theirs = [t for sid in foes for t in _types(sid)]

    def score(item):
        i, p = item
        mine = _damaging_move_types(p)
        off = sum(min(4.0, max((_attack_mult(a, _types(sid)) for a in mine), default=0.5)) for sid in foes) / len(foes)
        taken = sum(_attack_mult(t, _types(p.species_id)) for t in theirs) / len(theirs) if theirs else 1.0
        return (2.0 * off - 1.5 * taken + 0.05 * p.level, p.level, -i)
    return max(near, key=score)[0]


def boss_lead_vs(party, trainer: str) -> int | None:
    """Slot of the Pokémon that should lead against `trainer` (a gym leader, an Elite Four member, "Gary"): the healthy attacker whose moves hit the trainer's team hardest and who takes the least from
    the trainer's attack types, the level a small tiebreak — not simply the highest level. A Charizard leading Lorelei's Water / Ice team eats a super-effective hit on turn one; a Pikachu hits
    most of it for double. Falls back to `boss_lead` for a trainer without team data."""
    from knowledge.gym_advice import _team, types_used
    from knowledge.team import _attack_mult, _damaging_move_types, _types
    foes = _team(trainer)
    able = [(i, p) for i, p in enumerate(party) if _can_lead(p)]
    if not able:
        return None
    if not foes:
        return boss_lead(party)
    theirs = types_used(trainer)[:4]

    def score(item):
        i, p = item
        mine = _damaging_move_types(p)
        off = sum(min(4.0, max((_attack_mult(a, _types(sid)) for a in mine), default=0.5)) for sid, _l, _m in foes) / len(foes)
        taken = sum(_attack_mult(t, _types(p.species_id)) for t in theirs) / len(theirs) if theirs else 1.0
        return (2.0 * off - 1.5 * taken + 0.05 * p.level, p.level, -i)
    return max(able, key=score)[0]

