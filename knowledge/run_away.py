"""Can the player run from this wild battle, or switch?  (Pure: Gen III `IsRunningFromBattleImpossible` and the B_ACTION_SWITCH case of
`HandleTurnActionSelectionState`, pokefirered src/battle_main.c.)

A foe's Shadow Tag, Arena Trap or Magnet Pull makes Run fail every turn. The old reply to a failed run was "the escape failed, try
again", so the model (and go_to's own flee) kept pressing RUN against a Diglett for ever instead of fighting it. The same abilities refuse a
voluntary switch, which that reply then recommended: a run spent 50 seconds on three switches the game would not make.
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
    return holding_ability(foe_ability, our_ability, our_types)


def holding_ability(foe_ability: int, our_ability: int, our_types: tuple) -> str:
    """The name of the foe ability that refuses a voluntary SWITCH ('' = none): the same three, but Run Away and the Smoke Ball do not help here."""
    if foe_ability == SHADOW_TAG:
        return _NAMES[SHADOW_TAG]
    if foe_ability == ARENA_TRAP and our_ability != LEVITATE and "FLY" not in our_types:
        return _NAMES[ARENA_TRAP]
    if foe_ability == MAGNET_PULL and "STL" in our_types:
        return _NAMES[MAGNET_PULL]
    return ""


def escape_refusal(ability: str, foe: str) -> str:
    """What to tell the model instead of pressing RUN."""
    return (f"Can't run: {foe}'s {ability} holds your Pokémon in place, so every Run fails — and so does switch_pokemon while this one is out. "
            "Fight it (use_move), use_item to heal, or catch() it if it is worth a ball.")


def switch_refusal(ability: str, foe: str) -> str:
    """What to tell the model instead of opening a party screen that will not let anyone out."""
    return (f"Can't switch: {foe}'s {ability} holds your Pokémon in place, so the game refuses every switch (and Run) until {foe} or your Pokémon faints. "
            "Nothing was pressed and no turn was spent. Fight it (use_move), use_item to heal, or catch() it if it is worth a ball.")
