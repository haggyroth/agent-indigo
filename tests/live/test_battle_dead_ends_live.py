"""use_item and switch_pokemon at the moments the game will not allow them (runs 20261223-004824 / -024735): each took 15-30 seconds of presses and then said "try again"."""
import json

from game.constants import Addr
from game.menu import forced_party_screen
from game.options import apply_battle_style
from game.state import GameContext
from live.harness import B1

ARENA_TRAP, HYPER_POTION = 71, 21
B0 = Addr.BATTLE_MON0_SPECIES              # gBattleMons[0]: our battler
MAX_FRAMES = 60 * 60          # a minute of game time: the turn an item costs is ~20 s, the old failure alone was 30


def _to_the_free_switch(live, monkeypatch) -> None:
    """Surge's gym at the 'Will you change POKéMON?' box: his Pokémon has fainted and another is coming."""
    live.load("vermilion_gym_surge")
    apply_battle_style(live.m, "shift")
    monkeypatch.setattr(live.c, "_shift_to_trainee", lambda: "")          # leave the box to the model (no automatic switch)
    for _ in range(40):
        live.heal_hp()
        if live.r.detect_context() != GameContext.IN_BATTLE:
            live.c._execute("challenge_leader", "{}")
            continue
        live.c._execute("use_move", json.dumps({"move": live.r.read_active_battle_moves()[1][0]}))
        if live.c._shift_prompt_live():
            return
    raise AssertionError("never reached the free-switch box")


def test_an_item_at_the_free_switch_prompt_is_used_and_keeps_our_pokemon_in(live, monkeypatch):
    _to_the_free_switch(live, monkeypatch)
    live.give_item(HYPER_POTION, 3)
    before = live.r.read_active_battle_personality()
    live.m.write16(B0 + 0x28, 40)                                     # hurt, so a Potion has something to do
    slot = next(i for i, p in enumerate(live.r.read_party()) if p.personality == before)
    live.m.write16(Addr.PARTY_DATA + 100 * slot + 0x56, 40)
    start = live.m.frame_count
    out = live.c._execute("use_item", json.dumps({"item": "Hyper Potion"}))
    assert out.startswith("Used Hyper Potion") and "healed" in out, out
    assert live.r.read_active_battle_personality() == before and live.m.frame_count - start < MAX_FRAMES


def test_an_item_after_our_pokemon_fainted_says_to_send_the_next_one(live):
    live.load("forced_stuck")
    assert forced_party_screen(live.m, live.r)
    start = live.m.frame_count
    out = live.c._execute("use_item", json.dumps({"item": "Potion"}))
    assert "No item was used" in out and "switch_pokemon" in out, out
    assert live.m.frame_count - start < 60 and forced_party_screen(live.m, live.r)


def _observation(live) -> str:
    from live.test_live_regressions import _observation as build
    return build(live, in_battle=True)


def test_arena_trap_refuses_a_switch_at_once_and_without_it_the_switch_works(live):
    live.load("post_hof_played")
    assert live.wild_battle()
    live.c._advance_dialog()
    live.m.write8(B1 + 0x20, ARENA_TRAP)
    party = live.r.read_party()
    me = live.r.read_active_battle_personality()
    other = next(i for i, p in enumerate(party) if p.personality != me and p.current_hp > 0)
    start = live.m.frame_count
    out = live.c._execute("switch_pokemon", json.dumps({"target": str(other + 1)}))
    assert "Can't switch" in out and "Arena Trap" in out, out
    assert live.r.read_active_battle_personality() == me and live.m.frame_count - start < 120
    held = _observation(live)
    assert "TRAPPED" in held and "Arena Trap" in held and "switch_pokemon to one" not in held, held
    live.m.write8(B1 + 0x20, 0)
    assert "TRAPPED" not in _observation(live)
    out = live.c._execute("switch_pokemon", json.dumps({"target": str(other + 1)}))
    assert out.startswith("Switched in"), out
