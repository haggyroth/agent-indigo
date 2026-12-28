"""The battle observation carries the party-vs-foe roster, the switch tip and the low-HP advice (#246) — no emulator."""
from types import SimpleNamespace

import pytest

pytest.importorskip("openai")

from agent.observation import Tick, _battle                      # noqa: E402
from game.state import PokemonStatus                              # noqa: E402


def mon(species, sid, hp, mx, moves, stats, nick="", level=10):
    names = list(moves) + [""] * (4 - len(moves))
    return PokemonStatus(slot=0, level=level, current_hp=hp, max_hp=mx, status="healthy", species_id=sid, species_name=species,
                         nickname=nick, move_names=names, pp=[20 if n else 0 for n in names], stats=stats)


class FakeReader:
    """Just enough of LeafGreenReader for _battle: Kakuna (14) is out against a Raticate (L20), Potions in the bag."""
    def __init__(self, active=14):
        self.client = SimpleNamespace(read32=lambda a: 0, read8=lambda a: 0)
        self.active = active

    def read_active_battle_species(self): return self.active
    def read_active_battle_usable_pp(self): return [0] * 4, ["Poison Sting", "Harden", "", ""], [20, 20, 0, 0], None, 0
    def read_enemy_lead(self):
        return PokemonStatus(slot=0, level=20, current_hp=40, max_hp=40, status="healthy", species_id=20, species_name="RATICATE")
    def read_foe_battler(self): return {"moves": ("Tackle",), "attack": 40, "sp_attack": 30, "speed": 40, "ability": 0}
    def read_items_pocket(self): return [(13, 3), (22, 1)]                 # 3 Potions, 1 Super Potion
    def read_battle_volatiles(self, _b=0): return {}
    def read_dex_owned(self, _sid): return False
    def read_bag(self): return {4: 0}                                       # no Poké Balls: no catch advice to build


def tick(party, active=14):
    run = SimpleNamespace(current_enemy="RATICATE", battle_is_trainer=False, battle_started=True)
    stm = SimpleNamespace(action_history=[])
    return Tick(state=SimpleNamespace(party=party), diff=None, in_battle=True, run=run, reader=FakeReader(active),
                tilemap=None, ltm=SimpleNamespace(data={}), stm=stm, map_key=(0, 0))


def test_the_battle_observation_has_the_roster_and_low_hp_advice():
    ivy = mon("IVYSAUR", 2, 0, 50, ["Vine Whip"], (50, 20, 20, 20, 20, 20), level=16)
    kak = mon("KAKUNA", 14, 6, 25, ["Poison Sting", "Harden"], (25, 8, 12, 5, 6, 6), nick="Sir Wiggle", level=8)
    pid = mon("PIDGEY", 16, 22, 22, ["Gust", "Tackle"], (22, 10, 30, 20, 8, 25), nick="Sky High", level=6)
    text = " | ".join(_battle(tick([ivy, kak, pid])))
    assert "Party vs Raticate [Normal]" in text and "1 Ivysaur FAINTED" in text
    assert "2 Sir Wiggle(Kakuna) ACTIVE 6/25" in text and "3 Sky High(Pidgey) 22/22" in text
    assert "Low HP: Sir Wiggle(Kakuna) 6/25" in text and "enough to KO it" in text
    assert "switch_pokemon('Sky High')" in text and "use_item('Super Potion')" in text and "flee_battle()" in text   # wild: may flee


def test_a_healthy_active_mon_gets_no_low_hp_line():
    kak = mon("KAKUNA", 14, 25, 25, ["Poison Sting", "Harden"], (25, 8, 12, 5, 6, 6), nick="Sir Wiggle", level=8)
    pid = mon("PIDGEY", 16, 22, 22, ["Gust"], (22, 10, 30, 20, 8, 25), level=6)
    text = " | ".join(_battle(tick([kak, pid])))
    assert "Party vs Raticate" in text and "Low HP" not in text


def _downed(trainer: bool, nxt=None):
    t = tick([mon("KAKUNA", 14, 25, 25, ["Poison Sting", "Harden"], (25, 8, 12, 5, 6, 6), level=8)])
    t.run.battle_is_trainer = trainer
    t.reader.read_enemy_lead = lambda: PokemonStatus(slot=0, level=20, current_hp=0, max_hp=40, status="healthy", species_id=20, species_name="RATICATE")
    t.reader.read_next_foe = lambda: nxt
    return " | ".join(_battle(t))


def test_a_fainted_trainer_foe_is_not_presented_as_the_opponent():
    text = _downed(True)
    assert "RATICATE has FAINTED" in text and "advance_dialog" in text
    assert "Best move" not in text and "Opponent HP" not in text and "Poison Sting" not in text


def test_the_next_foe_is_named_when_the_game_has_announced_it():
    onix = PokemonStatus(slot=1, level=53, current_hp=118, max_hp=118, status="healthy", species_id=95, species_name="Onix")
    text = _downed(True, onix)
    assert "NEXT FOE: Onix L53 [ROC/GRD]" in text


def test_the_next_foes_ability_counts():
    """Weezing (Levitate): the advice was Earthquake, and the switch-in simply floated above it."""
    t = tick([mon("SANDSLASH", 40, 100, 100, ["Earthquake", "Slash"], (89, 163, 0, 0), level=40)])
    t.run.battle_is_trainer = True
    t.reader.read_enemy_lead = lambda: PokemonStatus(slot=0, level=20, current_hp=0, max_hp=40, status="healthy", species_id=20, species_name="RATICATE")
    t.state.party.append(mon("PIDGEOT", 18, 100, 100, ["Wing Attack"], (100, 80, 75, 70, 70, 91), level=40))

    def text(ability):
        t.reader.read_next_foe = lambda: PokemonStatus(slot=1, level=40, current_hp=90, max_hp=90, status="healthy", species_id=110, species_name="Weezing", ability=ability)
        return " | ".join(_battle(t))
    assert "Earthquake" in text(0) and "Earthquake" not in text(26)


def test_a_fainted_wild_foe_gets_no_catch_or_move_advice():
    text = _downed(False)
    assert "wild RATICATE has FAINTED" in text and "catch" not in text.lower() and "Best move" not in text


def test_read_game_state_calls_a_fainted_pokemon_fainted():
    from agent.lm_studio_client import AgentClient
    from game.state import GameContext
    party = [mon("IVYSAUR", 2, 0, 166, ["Vine Whip"], (166, 20, 20, 20, 20, 20)), mon("PIDGEY", 16, 22, 22, ["Gust"], (22, 10, 30, 20, 8, 25))]
    state = SimpleNamespace(party=party, context=GameContext.OVERWORLD, in_battle=False, badges=0, map_bank=3, map_id=0, player_x=1, player_y=1)
    c = AgentClient.__new__(AgentClient)
    c.reader = SimpleNamespace(read_state=lambda: state)
    c.mgba = SimpleNamespace()
    out = c._execute("read_game_state", "{}")
    assert '"fainted"' in out and '"healthy"' in out


def test_stat_changes_on_both_sides_reach_the_model():
    t = tick([mon("KAKUNA", 14, 25, 25, ["Poison Sting", "Harden"], (25, 8, 12, 5, 6, 6), level=8)])
    t.reader.read_stat_stages = lambda b: {"accuracy": -3} if b == 0 else {"Attack": 2, "Defense": -1}
    text = " | ".join(_battle(t))
    assert "yours: accuracy -3; foe: Attack +2, Defense -1." in text and "Switching out clears the drops" in text


def test_no_stat_line_when_nothing_has_changed():
    t = tick([mon("KAKUNA", 14, 25, 25, ["Poison Sting", "Harden"], (25, 8, 12, 5, 6, 6), level=8)])
    t.reader.read_stat_stages = lambda b: {}
    assert "Stat changes" not in " | ".join(_battle(t))


def test_stat_stages_are_decoded_from_the_battler():
    from game.memory_reader import LeafGreenReader
    r = LeafGreenReader.__new__(LeafGreenReader)
    r.client = SimpleNamespace(read16=lambda a: 18, read_range=lambda a, n: bytes([8, 6, 6, 6, 5, 3, 7]))
    assert r.read_stat_stages(0) == {"Attack": 2, "Sp. Def": -1, "accuracy": -3, "evasion": 1}
    r.client.read_range = lambda a, n: bytes([0xFF] * 7)
    assert r.read_stat_stages(0) == {}
