"""Run against a trapping foe: refused at once, with the reason, instead of a pressed-and-failed loop (a watched run met Diglett's Arena Trap for ever)."""
from game.state import GameContext
from live.harness import B1

SHADOW_TAG, ARENA_TRAP = 23, 71


def _foe_with(live, ability):
    live.load("post_hof_played")
    assert live.wild_battle()
    live.c._advance_dialog()
    live.m.write8(B1 + 0x20, ability)


def test_shadow_tag_refuses_run_without_pressing_anything(live):
    _foe_with(live, SHADOW_TAG)
    frames = live.m.frame_count
    out = live.c._flee_battle()
    assert "Can't run" in out and "Shadow Tag" in out, out
    assert live.r.detect_context() == GameContext.IN_BATTLE
    assert live.m.frame_count - frames < 120, "refusing must not spend a run's worth of presses"


def test_arena_trap_is_refused_unless_the_lead_flies(live):
    _foe_with(live, ARENA_TRAP)
    from game.constants import SPECIES_NAMES
    from knowledge.leafgreen_data import POKEMON_TYPES
    lead = SPECIES_NAMES.get(live.r.read_active_battle_species(), "")
    flies = "FLY" in POKEMON_TYPES.get(lead.upper(), ())
    out = live.c._flee_battle()
    assert ("Can't run" not in out) == flies, (lead, out)
