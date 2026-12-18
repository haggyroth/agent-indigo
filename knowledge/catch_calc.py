"""Catch-rate calculator (pure; no I/O): the chance one thrown ball catches the wild Pokémon on screen.

It is `Cmd_handleballthrow` from the pokefirered decomp, step for step, integer division included, so the numbers are the game's own and not an
estimate (the only chance left is the shake rolls):

    odds = (catchRate * ballBonus / 10) * (3·maxHP − 2·HP) / (3·maxHP)         ballBonus in tenths: Poké 10, Great 15, Ultra 20 …
    odds ×2 asleep / frozen, ×1.5 poisoned / burned / paralysed                  (Gen III has no other status or rate modifier)
    odds > 254               → caught, no roll (the Master Ball, a full-health 255 on an Ultra Ball when asleep …)
    else shake = 1048560 / ⌊⌊16711680 / odds⌋^½⌋^½ ; it needs FOUR rolls, each `Random16() < shake`, so  P = (shake / 65536)^4

The observation shows this the way it shows damage (knowledge.matchup / knowledge.catch_guard): a line of numbers the model can act on — which ball, and
what would lift the chance (sleep, a lower HP) — instead of "weaken it first (low HP raises the catch rate)", which says neither how much nor how far.
Not modelled: the Safari Zone (its own rate: safari('ball') / 'bait' / 'rock'), the Pokémon Tower ghost and trainers (nothing can be caught).
"""
from __future__ import annotations

from math import isqrt

from knowledge.catch_rates import CATCH_RATES
from knowledge.one_shot import BALL_NAMES, MASTER_BALL

POKE_BALL, GREAT_BALL, ULTRA_BALL = 4, 3, 2
NET_BALL, DIVE_BALL, NEST_BALL, REPEAT_BALL, TIMER_BALL, LUXURY_BALL, PREMIER_BALL = 6, 7, 8, 9, 10, 11, 12
FIXED_BONUS = {ULTRA_BALL: 20, GREAT_BALL: 15, POKE_BALL: 10, LUXURY_BALL: 10, PREMIER_BALL: 10}     # tenths (10 = ×1)
SURE = 254                                                  # odds above this are a catch without a roll
SHAKES = 4                                                  # BALL_3_SHAKES_SUCCESS: the ball wobbles three times, then clicks
ASLEEP_OR_FROZEN = ("asleep", "frozen")
OTHER_STATUS = ("poisoned", "burned", "paralyzed", "badly_poisoned")


def ball_bonus(ball: int, *, foe_types=(), foe_level: int = 0, caught_before: bool = False, turns: int = 0, underwater: bool = False) -> int:
    """The ball's multiplier in tenths (10 = ×1). Net: water / bug ×3. Nest: (40 − level)/10, ≥ ×1. Repeat: ×3 on a species you own.
    Timer: (turns + 10)/10 up to ×4. Dive: ×3.5 underwater only."""
    if ball in FIXED_BONUS:
        return FIXED_BONUS[ball]
    if ball == NET_BALL:
        return 30 if {"WAT", "BUG"} & set(foe_types or ()) else 10
    if ball == NEST_BALL:
        return 10 if foe_level >= 40 else max(10, 40 - foe_level)
    if ball == REPEAT_BALL:
        return 30 if caught_before else 10
    if ball == TIMER_BALL:
        return min(40, turns + 10)
    if ball == DIVE_BALL:
        return 35 if underwater else 10
    return 10


def status_class(status: str) -> str:
    """'sleep' (asleep / frozen: ×2), 'other' (poison, burn, paralysis: ×1.5) or '' — from game.memory_reader.decode_status's words."""
    s = (status or "").lower()
    if any(w in s for w in ASLEEP_OR_FROZEN):
        return "sleep"
    return "other" if any(w in s for w in OTHER_STATUS) else ""


def odds(catch_rate: int, bonus: int, hp: int, max_hp: int, status: str = "") -> int:
    """The game's `odds` integer for one throw (0 when the HP numbers are unusable). > 254 means the ball cannot fail."""
    if max_hp <= 0 or hp <= 0 or catch_rate <= 0:
        return 0
    o = (catch_rate * bonus // 10) * (max_hp * 3 - min(hp, max_hp) * 2) // (3 * max_hp)
    cls = status_class(status)
    if cls == "sleep":
        o *= 2
    elif cls == "other":
        o = o * 15 // 10
    return o


def throw_chance(o: int) -> float:
    """P(this throw catches) for `odds` o: 1.0 above 254, else all four shake rolls passing."""
    if o > SURE:
        return 1.0
    if o <= 0:
        return 0.0
    shake = min(65536, 1048560 // isqrt(isqrt(16711680 // o))) / 65536
    return shake ** SHAKES


def chance(species_id: int, ball: int, hp: int, max_hp: int, status: str = "", *, foe_types=(), foe_level: int = 0,
           caught_before: bool = False, turns: int = 0) -> float | None:
    """One throw of `ball` at this wild Pokémon, or None when the species' catch rate is unknown."""
    if ball == MASTER_BALL:
        return 1.0
    rate = CATCH_RATES.get(species_id)
    if rate is None:
        return None
    bonus = ball_bonus(ball, foe_types=foe_types, foe_level=foe_level, caught_before=caught_before, turns=turns)
    return throw_chance(odds(rate, bonus, hp, max_hp, status))


def _pct(p: float) -> str:
    if p >= 0.995:
        return "100%"
    if p < 0.01:
        return "<1%" if p > 0 else "0%"
    return f"{p * 100:.0f}%"


def _label(ball: int) -> str:
    return BALL_NAMES.get(ball, f"ball #{ball}")


def throws_note(p: float) -> str:
    """'~3 throws' — the average number of balls it takes at chance `p` (a Pokémon that never gets caught: '')."""
    if p >= 0.995 or p <= 0:
        return ""
    n = 1 / p
    return f"~{n:.0f} throws" if n >= 2 else ""


def report(name: str, species_id: int, level: int, hp: int, max_hp: int, status: str, balls: dict, *, foe_types=(), caught_before: bool = False,
           default_ball: int = 0, turns: int = 0) -> str:
    """The observation line for a wild foe, or '' (unknown species, no balls, nothing left to catch).

    `balls` = {ball item id: count}. `default_ball`: the ball a bare catch() throws (the first non-Master ball in the Balls pocket), so the line can say when
    ball='…' is worth asking for."""
    rate = CATCH_RATES.get(species_id)
    have = {b: n for b, n in (balls or {}).items() if n and b in BALL_NAMES}
    if rate is None or not have or hp <= 0 or max_hp <= 0:
        return ""
    cls = status_class(status)
    kw = dict(foe_types=foe_types, foe_level=level, caught_before=caught_before, turns=turns)
    rows = []                                                # (chance, ball)
    for b in have:
        p = chance(species_id, b, hp, max_hp, status, **kw)
        if p is not None:
            rows.append((p, b))
    if not rows:
        return ""
    rows.sort(key=lambda r: (r[1] != MASTER_BALL, -r[0]))     # the Master Ball first, then the strongest
    shown = ", ".join(f"{_label(b)} {'≥' if b == TIMER_BALL else ''}{_pct(p)} ({have[b]} left)" for p, b in rows)
    cond = "asleep" if cls == "sleep" else "statused (×1.5)" if cls else "no status"
    head = f"CATCH ODDS per throw — {name} L{level} (catch rate {rate}), {hp}/{max_hp} HP, {cond}: {shown}."
    usable = [(p, b) for p, b in rows if b != MASTER_BALL] or rows
    best_p, best = usable[0]
    out = [head]
    if best_p < 0.995:
        out.append(f"Best non-Master: {_label(best)}" + (f", {throws_note(best_p)}" if throws_note(best_p) else "") + ".")
    default_p = (chance(species_id, default_ball, hp, max_hp, status, **kw) or 0) if default_ball in have else 1.0
    if default_ball and default_ball != best and default_ball in have and (best_p - default_p >= 0.05 or best_p >= 1.3 * default_p):      # +5 points, or a ratio: 7% vs 3% is a big gain
        out.append(f"A bare catch() throws your {_label(default_ball)}: pass catch(ball='{_label(best)}') for the better odds.")
    # What would lift it: the best ball when it is asleep, and when the foe is at 1 HP — only when it is worth the words.
    lifts = []
    if cls != "sleep" and best_p < 0.995:
        p_sleep = chance(species_id, best, hp, max_hp, "asleep", **kw)
        if p_sleep is not None and p_sleep - best_p >= 0.05:
            lifts.append(f"{_pct(p_sleep)} if it is put to sleep")
    if hp > 1 and best_p < 0.995:
        p_low = chance(species_id, best, 1, max_hp, status, **kw)
        if p_low is not None and p_low - best_p >= 0.05:
            lifts.append(f"{_pct(p_low)} at 1 HP")
    if lifts:
        out.append(f"{_label(best)} rises to {' · '.join(lifts)}.")
    return " ".join(out)
