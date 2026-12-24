"""Who is on the field, on the real game: a foe that used Transform is still what it was (a Ditto was logged, and KO'd, as "Snorlax" in run 20261223-004824), and the message that hands
a battle over names the Pokémon the game is about to send out, not the one that fought last (6 wrong names in run 20261223-024735)."""
import json

from game.constants import Addr
from game.state import GameContext, true_species
from live.harness import B1

TRANSFORM = 144


def test_a_foe_that_transforms_keeps_its_identity(live):
    from agent import events
    live.load("threemon")
    live.patch_mon(0, moves=[45, 0, 0, 0], pps=[40, 0, 0, 0])             # Growl: nobody faints
    live.boost_party()
    assert live.wild_battle()
    live.c._advance_dialog()
    foe = live.r.read_enemy_lead()
    ours = live.r.read_active_battle_species()
    assert not foe.true_id and foe.species_id != ours
    for i in range(4):                                                      # whatever it picks is Transform
        live.m.write16(B1 + 0x0C + 2 * i, TRANSFORM)
        live.m.write8(B1 + 0x24 + i, 10)
    out = live.c._execute("use_move", json.dumps({"move": "Growl"}))
    now = live.r.read_enemy_lead()
    assert now.species_id == ours and true_species(now) == (foe.species_id, foe.species_name), out
    assert f"{foe.species_name} (as " in out, out
    events.observe(live.r)
    assert events.current_foe().startswith(foe.species_name)


class BattleUp(Exception):
    pass


def _stop_on_the_first_battle_frame(live) -> None:
    """Wander until the battle screen is up, and not one frame longer: gBattleMons still holds the last battle's Pokémon there."""
    real = live.m.run_frames

    def one_by_one(n):
        for _ in range(n):
            real(1)
            if live.r.detect_context() == GameContext.IN_BATTLE:
                raise BattleUp
    live.m.run_frames = one_by_one
    try:
        live.wild_battle()
    except BattleUp:
        return
    finally:
        del live.m.run_frames
    raise AssertionError("no battle started")


def test_the_hand_over_names_the_pokemon_the_game_sends_out(live):
    live.load("threemon")
    live.boost_party()
    assert live.wild_battle()
    live.c._advance_dialog()
    assert live.c._execute("switch_pokemon", json.dumps({"target": "2"})).startswith("Switched in")      # the LAST battle ends with somebody else out
    live.set_foe_hp(1)
    for _ in range(6):
        if live.r.detect_context() != GameContext.IN_BATTLE:
            break
        live.c._execute("flee_battle", "{}")
    assert live.r.detect_context() == GameContext.OVERWORLD
    _stop_on_the_first_battle_frame(live)
    assert live.r.read_active_battle_species() != live.r.read_party()[0].species_id, "nothing stale to be misled by"
    note = live.c._lead_note()                                              # what go_to says the moment the battle screen is up
    lead = live.r.read_party()[0]
    assert live.m.read32(Addr.BATTLE_MAIN_FUNC) != Addr.BATTLE_MAIN_ACTION_SELECT, "the battle is already at its first turn: nothing is tested"
    assert f"L{lead.level} {lead.current_hp}/{lead.max_hp}" in note and (lead.nickname or lead.species_name) in note and "move_" not in note, note
    live.c._advance_dialog()
    assert live.r.read_active_battle_personality() == lead.personality
