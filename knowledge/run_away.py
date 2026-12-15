"""Can the player run from this wild battle?  (Pure: Gen III `IsRunningFromBattleImpossible`, pokefirered src/battle_main.c.)

A foe's Shadow Tag, Arena Trap or Magnet Pull makes Run fail every turn. The old reply to a failed run was "the escape failed, try
again", so the model (and go_to's own flee) kept pressing RUN against a Diglett for ever instead of fighting it.
"""
from __future__ import annotations

SHADOW_TAG, LEVITATE, MAGNET_PULL, RUN_AWAY, ARENA_TRAP = 23, 26, 42, 50, 71
SMOKE_BALL = 194
_NAMES = {SHADOW_TAG: "Shadow Tag", ARENA_TRAP: "Arena Trap", MAGNET_PULL: "Magnet Pull"}


def trapping_ability(foe_ability: int, our_ability: int, our_types: tuple, our_item: int = 0) -> str:
    """The name of the foe ability that stops us running ('' = it does not). Run Away and a held Smoke Ball always escape; Shadow Tag
    holds everyone; Arena Trap spares Flying types and Levitate; Magnet Pull holds Steel types only."""
    if our_ability == RUN_AWAY or our_item == SMOKE_BALL:
        return ""
    if foe_ability == SHADOW_TAG:
        return _NAMES[SHADOW_TAG]
    if foe_ability == ARENA_TRAP and our_ability != LEVITATE and "FLY" not in our_types:
        return _NAMES[ARENA_TRAP]
    if foe_ability == MAGNET_PULL and "STL" in our_types:
        return _NAMES[MAGNET_PULL]
    return ""


def escape_refusal(ability: str, foe: str) -> str:
    """What to tell the model instead of pressing RUN."""
    return (f"Can't run: {foe}'s {ability} holds your Pokémon in place, so every Run fails. Fight it (use_move) — or catch() it if it is worth a ball. "
            f"A switch to a Pokémon it does not hold (Flying type or Levitate vs Arena Trap; a non-Steel vs Magnet Pull) lets you run next turn."
            if ability != "Shadow Tag" else
            f"Can't run: {foe}'s Shadow Tag holds every Pokémon, so every Run fails. Fight it (use_move) or catch() it if it is worth a ball.")
