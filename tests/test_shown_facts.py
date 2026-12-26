"""What the model reads about its party and its place: slots counted as the tools count them, places by name."""
import json
from types import SimpleNamespace as NS

import pytest

from conftest import FakeClient, stage_overworld
from game.constants import Addr
from game.memory_reader import LeafGreenReader
from game.state import GameContext, GameState, PokemonStatus


def _mon(slot, name, sid, hp, level=20, moves=(1, 0, 0, 0)):
    return PokemonStatus(slot=slot, species_id=sid, species_name=name, current_hp=hp, max_hp=50, level=level, status="healthy", move_ids=list(moves), personality=sid)


def _state(*party):
    return GameState(context=GameContext.OVERWORLD, party=list(party), party_count=len(party), map_bank=6, map_id=3,
                     badges=0, badge_bits=0, player_x=4, player_y=5, screen_fading=False)


def test_the_change_notes_name_the_pokemon_and_count_slots_from_one():
    before = _state(_mon(0, "Pidgeot", 18, 50), _mon(1, "Venusaur", 3, 50))
    after = _state(_mon(0, "Pidgeot", 18, 30), _mon(1, "Venusaur", 3, 50, level=21, moves=(1, 2, 0, 0)))
    notes = LeafGreenReader(FakeClient(), decrypt=False).diff(before, after).notes
    assert notes == ["Pidgeot (slot 1) took damage: 50→30 HP", "Venusaur (slot 2) leveled up: 20→21", "Venusaur (slot 2) learned a new move"]


def test_read_game_state_counts_slots_like_switch_pokemon_and_names_the_place():
    pytest.importorskip("openai")
    from agent.lm_studio_client import AgentClient
    from knowledge.targets import resolve_mon
    party = [_mon(0, "Pidgeot", 18, 50), _mon(1, "Venusaur", 3, 50)]
    c = AgentClient.__new__(AgentClient)
    c.reader = NS(read_state=lambda: _state(*party))
    said = json.loads(c._execute_inner("read_game_state", "{}"))
    assert said["map"] == "Pewter City Mart"
    for row in said["party"]:
        assert party[resolve_mon(str(row["slot"]), party).index].species_name == row["species"]


def test_the_state_line_names_an_interior():
    from agent.state_tail import _signature_and_text
    reader = NS(read_state=lambda: _state(_mon(0, "Pidgeot", 18, 50)))
    assert _signature_and_text(reader)[1].startswith("[OVERWORLD · Pewter City Mart (")


def test_a_trainer_walking_up_is_told_from_ordinary_talk():
    fc = FakeClient()
    stage_overworld(fc)
    reader = LeafGreenReader(fc, decrypt=False)
    assert not reader.trainer_approaching() and not reader.script_running()
    fc.set8(Addr.FIELD_LOCKED, 1)
    fc.set8(Addr.SCRIPT_STATUS, 1)
    fc.set32(Addr.TASKS_BASE, Addr.TRAINER_SEES_TASK)
    fc.set8(Addr.TASKS_BASE + 4, 1)
    assert reader.trainer_approaching() and reader.detect_context() == GameContext.DIALOG_OPEN
