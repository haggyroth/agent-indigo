"""Surf (and every other badge-gated field move) is refused up front without its badge — the run that stood on Route 12's pier for 190 s pressing A at water."""
from types import SimpleNamespace

import pytest

pytest.importorskip("openai")
from agent.lm_studio_client import AgentClient  # noqa: E402
from game.state import GameContext  # noqa: E402
from tests.test_sweep_driver import FOREST, Game, _client  # noqa: E402


def _hm_client(mask: int, knows=(57,)):
    c = AgentClient.__new__(AgentClient)
    mon = SimpleNamespace(move_ids=list(knows), move_names=[], max_hp=40)
    c.reader = SimpleNamespace(read_badges=lambda: (bin(mask).count("1"), mask), read_party=lambda: [mon],
                               detect_context=lambda: GameContext.OVERWORLD, read_current_map=lambda: (3, 30))
    return c


def test_surf_needs_the_soul_badge():
    assert not _hm_client(0b1111)._can_surf()                  # four badges: Koga's is the fifth
    assert _hm_client(0b11111)._can_surf()
    assert not _hm_client(0b11111, knows=())._can_surf()       # the badge alone is not enough


def test_use_hm_surf_refuses_at_once_without_the_badge():
    c = _hm_client(0b1111)
    c._surf = lambda: pytest.fail("must not even try to Surf")
    out = c._use_hm("surf")
    assert "Soul Badge" in out and "yet" in out


def test_each_field_move_names_its_badge():
    for move, bit, badge in (("cut", 1, "Cascade"), ("strength", 3, "Rainbow"), ("flash", 0, "Boulder")):
        mid = {"cut": 15, "strength": 70, "flash": 148}[move]
        out = _hm_client(0xFF & ~(1 << bit), knows=(mid,))._use_hm(move)
        assert badge in out


def test_a_gated_map_is_noted_once_and_skipped_without_travelling():
    g = Game()
    c = _client(g)
    far = tuple(FOREST["maps"][0])
    g.map = (1, 1)                                             # elsewhere: the area's map needs a trip
    c._gate_preview = lambda target: "Route 16's Snorlax is still asleep"
    out = c._sweep("Viridian Forest")
    assert not [e for e in g.log if e[0] == "travel"]
    assert "not reachable yet" in out and "Snorlax" in out and far is not None
