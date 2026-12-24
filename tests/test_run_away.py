"""knowledge.run_away: which foe abilities stop a wild-battle Run (pokefirered IsRunningFromBattleImpossible)."""
from knowledge.run_away import ARENA_TRAP, LEVITATE, MAGNET_PULL, RUN_AWAY, SHADOW_TAG, SMOKE_BALL, escape_refusal, holding_ability, switch_refusal, trapping_ability


def test_shadow_tag_holds_everyone():
    assert trapping_ability(SHADOW_TAG, 0, ("PSY",)) == "Shadow Tag"
    assert trapping_ability(SHADOW_TAG, LEVITATE, ("FLY",)) == "Shadow Tag"


def test_arena_trap_spares_flying_types_and_levitate():
    assert trapping_ability(ARENA_TRAP, 0, ("GRD",)) == "Arena Trap"
    assert trapping_ability(ARENA_TRAP, 0, ("NOR", "FLY")) == ""
    assert trapping_ability(ARENA_TRAP, LEVITATE, ("PSY",)) == ""


def test_magnet_pull_holds_steel_types_only():
    assert trapping_ability(MAGNET_PULL, 0, ("ELE", "STL")) == "Magnet Pull"
    assert trapping_ability(MAGNET_PULL, 0, ("ELE",)) == ""


def test_run_away_and_smoke_ball_always_escape():
    assert trapping_ability(SHADOW_TAG, RUN_AWAY, ("PSY",)) == ""
    assert trapping_ability(ARENA_TRAP, 0, ("GRD",), our_item=SMOKE_BALL) == ""


def test_an_ordinary_foe_does_not_trap():
    assert trapping_ability(0, 0, ("GRD",)) == ""
    assert trapping_ability(9, 9, ("STL",)) == ""


def test_the_refusal_names_the_foe_and_ability_and_tells_the_model_to_fight():
    msg = escape_refusal("Arena Trap", "Diglett")
    assert "Diglett" in msg and "Arena Trap" in msg and "use_move" in msg
    assert "Shadow Tag" in escape_refusal("Shadow Tag", "Wobbuffet")


def test_the_same_abilities_refuse_a_switch_and_run_away_does_not_help():
    """HandleTurnActionSelectionState, B_ACTION_SWITCH: no Run Away / Smoke Ball exception there."""
    assert holding_ability(ARENA_TRAP, RUN_AWAY, ("NOR",)) == "Arena Trap"
    assert holding_ability(SHADOW_TAG, RUN_AWAY, ("PSY",)) == "Shadow Tag"
    assert holding_ability(ARENA_TRAP, 0, ("NOR", "FLY")) == "" == holding_ability(ARENA_TRAP, LEVITATE, ("PSY",))
    assert holding_ability(MAGNET_PULL, 0, ("ELE", "STL")) == "Magnet Pull" and holding_ability(MAGNET_PULL, 0, ("ELE",)) == ""


def test_neither_refusal_recommends_the_switch_the_game_would_refuse():
    for ability in ("Arena Trap", "Shadow Tag", "Magnet Pull"):
        assert "lets you run" not in escape_refusal(ability, "Diglett") and "switch_pokemon" in escape_refusal(ability, "Diglett")
        assert "Can't switch" in switch_refusal(ability, "Diglett") and "use_move" in switch_refusal(ability, "Diglett")
