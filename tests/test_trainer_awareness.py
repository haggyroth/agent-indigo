"""The battle observation says who the battle is against: Gym Leader, Elite Four member, rival, Champion or a route trainer."""
from types import SimpleNamespace

import pytest

from game.constants import Addr
from game.memory_reader import LeafGreenReader
from knowledge.battle import trainer_intro


def test_a_gym_leader_comes_with_city_type_and_badge():
    line = trainer_intro("LEADER", "KOGA", 3, 4)
    assert line == "You are battling GYM LEADER Koga of Fuchsia City (Poison-type gym, Soul Badge). Their team: 3 of 4 Pokémon still standing."


@pytest.mark.parametrize("name,later", [("LORELEI", "Bruno, Agatha, Lance, the Champion"), ("AGATHA", "Lance, the Champion"), ("LANCE", "the Champion")])
def test_an_elite_four_member_and_who_is_left(name, later):
    line = trainer_intro("ELITE FOUR", name, 5, 5)
    assert f"ELITE FOUR {name.title()}." in line and f"Still to come after this: {later}." in line


def test_the_champion_and_the_rival_never_show_the_placeholder_name():
    assert "TERRY" not in trainer_intro("CHAMPION", "TERRY").upper() and "CHAMPION" in trainer_intro("CHAMPION", "TERRY")
    assert trainer_intro("RIVAL", "TERRY", 2, 4) == "You are battling your RIVAL. Their team: 2 of 4 Pokémon still standing."


def test_the_rocket_boss_and_a_route_trainer():
    assert trainer_intro("BOSS", "GIOVANNI").startswith("You are battling Giovanni, the boss of Team Rocket.")
    assert trainer_intro("BUG CATCHER", "CALE").startswith("You are battling Bug Catcher Cale.")


def test_nothing_to_say_without_a_class_or_name():
    assert trainer_intro("", "") == ""


class _Client:
    def __init__(self, flags=0x0C, tid=411):
        self.flags, self.tid = flags, tid

    def read32(self, a): return self.flags if a == Addr.BATTLE_TYPE_FLAGS else 0
    def read16(self, a): return self.tid if a == Addr.TRAINER_OPPONENT else 0

    def read_range(self, a, n):
        enc = lambda s: bytes(0 if ch == " " else 0xBB + ord(ch) - 65 for ch in s) + b"\xff"
        if a == Addr.TRAINERS_TABLE + 40 * self.tid:
            return (bytes([0, 87, 0, 0]) + enc("BRUNO")).ljust(n, b"\xff")
        if a == Addr.TRAINER_CLASS_NAMES + 13 * 87:
            return enc("ELITE FOUR").ljust(n, b"\xff")
        raise AssertionError(hex(a))


def _reader(client):
    r = LeafGreenReader.__new__(LeafGreenReader)
    r.client = client
    return r


def test_the_opponent_is_read_from_the_trainer_table():
    assert _reader(_Client()).read_trainer_opponent() == (411, "ELITE FOUR", "BRUNO")


@pytest.mark.parametrize("flags", [0, 0x04, 0x0A, 0x0C | 0x80000, 0x0C | 0x800])
def test_no_opponent_for_wild_link_or_tower_battles(flags):
    assert _reader(_Client(flags=flags)).read_trainer_opponent() is None


def test_a_garbage_id_is_refused():
    assert _reader(_Client(tid=5000)).read_trainer_opponent() is None


def test_the_leader_brief_reaches_the_battle_observation():
    pytest.importorskip("openai")
    from agent.observation import _opponent_trainer
    foe = SimpleNamespace(current_hp=50)
    reader = SimpleNamespace(read_trainer_opponent=lambda: (418, "LEADER", "KOGA"), read_enemy_party=lambda: [foe] * 4)
    text = " | ".join(_opponent_trainer(SimpleNamespace(reader=reader)))
    assert "GYM LEADER Koga" in text and "Their team: Koga: Koffing" in text


def test_a_wild_battle_adds_nothing():
    pytest.importorskip("openai")
    from agent.observation import _opponent_trainer
    assert _opponent_trainer(SimpleNamespace(reader=SimpleNamespace(read_trainer_opponent=lambda: None))) == []
