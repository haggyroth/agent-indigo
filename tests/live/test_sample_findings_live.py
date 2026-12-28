"""What the 20-run sample check of 2026-12-27 found, against the real game: abilities from the ROM, balls that hold a Pokémon, Route 9 from the east, the VS Seeker indoors, a gym battle's opening line."""
import json
from types import SimpleNamespace as NS

import pytest

from game.state import GameContext
from knowledge import sweeps


@pytest.mark.parametrize("species,slot,ability", [("Bulbasaur", 0, 65), ("Weezing", 0, 26), ("Gengar", 1, 26), ("Snorlax", 0, 17), ("Snorlax", 1, 47), ("Pikachu", 0, 9)])
def test_a_species_ability_is_read_from_the_rom(live, species, slot, ability):
    from game.constants import SPECIES_NAMES
    sid = next(i for i, n in SPECIES_NAMES.items() if n.lower() == species.lower())
    if slot and live.r.ability_of(NS(species_id=sid, ability_slot=1)) == 0:
        slot = 0                                                            # a species with one ability always has slot 0
    assert live.r.ability_of(NS(species_id=sid, ability_slot=slot)) == ability


def test_the_eevee_ball_is_a_gift_and_not_an_item(live):
    live.load("post_surge")
    live.warp_to((10, 11), 7, 5)
    assert live.r.read_pokemon_balls() == {(7, 3): "Eevee"} and live.r.read_item_ball_tiles() == []


def test_from_lavender_to_cerulean_without_fly_or_tea(live):
    """Past Route 9's Cut tree from the east: it used to be refused ("the guards want the Tea")."""
    live.load("post_surge")
    live.defeat_all_trainers()
    live.patch_mon(0, moves=[15, 33, 0, 0], pps=[30, 35, 0, 0])             # Cut
    live.set_flag(0x237)
    live.set_badges(0b111)
    live.give_key_item(265)                                                 # the S.S. Ticket: Route 9 is shut without it
    live.warp_to((3, 4), 18, 7)
    live.repel()
    out = ""
    for _ in range(25):
        out = str(live.c._execute("go_to", json.dumps({"destination": "Cerulean City", "force": True})))
        if live.r.detect_context() == GameContext.IN_BATTLE:
            live.c._execute("flee_battle", "{}")
        elif tuple(live.r.read_current_map()) == (3, 3):
            break
    assert tuple(live.r.read_current_map()) == (3, 3), out


def test_the_vs_seeker_is_not_tried_indoors(live):
    live.load("post_surge")
    live.give_key_item(362)
    live.warp_to((10, 11), 7, 5)
    out = live.c._quest_tool("rematch")
    assert "does not work in" in out and "outdoors" in out and live.r.detect_context() == GameContext.OVERWORLD


def test_silph_cos_rockets_are_gone_once_giovanni_is_beaten(live):
    live.load("blaine_won")
    assert live.r.read_flag(0x3E) and live.r.read_flag(83)                  # Giovanni beaten there, and the flag the building's trainers share
    assert len(sweeps.gone_trainers("Silph Co.", live.r.read_flag)) == 27                    # three were fought before he fell
