"""Sweeping past obstacles (watched runs 2026-12-03/05): wandering trainers, trees far off screen, Route 15's upper path (in from Route 14), islands, and not re-walking what is out of reach."""
from types import SimpleNamespace

import pytest

pytest.importorskip("openai")
from agent.lm_studio_client import AgentClient  # noqa: E402
from agent.skills.sweep import _island  # noqa: E402
from game.constants import Addr  # noqa: E402
from game.memory_reader import LeafGreenReader  # noqa: E402
from tests.test_sweep_driver import Game, _client  # noqa: E402


def _template(local, gfx, x, y, flag=0, kind=0):
    b = bytearray(Addr.OBJECT_TEMPLATE_SIZE)
    b[0], b[1], b[2] = local, gfx, kind
    b[4:6], b[6:8] = x.to_bytes(2, "little"), y.to_bytes(2, "little")
    b[20:22] = flag.to_bytes(2, "little")
    return bytes(b)


def test_object_templates_are_bounded_by_the_map_count_and_skip_clones():
    rows = [_template(1, 95, 5, 6, flag=0x14), _template(2, 95, 73, 7, kind=1), _template(3, 92, 20, 6), _template(4, 95, 9, 9)]   # the 4th is a previous map's leftover
    raw = b"".join(rows) + bytes(Addr.OBJECT_TEMPLATE_SIZE * (Addr.OBJECT_TEMPLATES_COUNT - len(rows)))
    sb1, events = 0x02025000, 0x08350000
    client = SimpleNamespace(read32=lambda a: {Addr.SAVEBLOCK1_PTR: sb1, Addr.MAP_HEADER + 4: events}[a],
                             read_range=lambda a, n: raw[:n], read8=lambda a: 3 if a == events else 0)
    r = LeafGreenReader.__new__(LeafGreenReader)
    r.client = client
    r._valid_ewram_ptr = lambda p: True
    assert r.read_object_templates() == [(1, 95, 5, 6, 0x14), (3, 92, 20, 6, 0)]
    r.read_flag = lambda f: f == 0x14                                          # that tree was cut (its temp flag set)
    assert r.read_map_objects_by_gfx([95]) == []


def test_an_island_is_a_small_patch_of_land_ringed_by_water():
    W, H = 10, 10
    sea = [[True] * W for _ in range(H)]
    land = [[False] * W for _ in range(H)]
    for x, y in ((4, 4), (5, 4), (4, 5)):
        land[y][x] = True
    assert _island({(4, 4)}, land, sea, W, H)
    big = [[True] * W for _ in range(H)]                                       # the mainland: no
    assert not _island({(4, 4)}, big, sea, W, H, limit=20)


def test_a_wandering_trainer_is_followed_to_where_it_stands_now():
    g = Game()
    c = _client(g)
    c.reader.read_object_templates = lambda: [(7, 1, 10, 37, 0)]
    c.reader.read_objects_by_local = lambda map_key=None: {7: (10, 33)}       # Route 14's Lukas paces up and down
    assert c._trainer_live_pos(10, 37) == (10, 33)
    assert c._trainer_live_pos(3, 3) == (3, 3)                                 # not a template: the spawn tile


def test_out_of_reach_targets_are_not_rewalked_until_something_changes():
    from knowledge.area_sweeps import AREAS
    g = Game(beaten=AREAS["Viridian Forest"]["trainers"])
    c = _client(g)
    tries = []
    c._pick_ball = lambda x, y: (tries.append((x, y)), ("", f"couldn't reach the item at ({x},{y})"))[1]
    c._enter_pocket = lambda *a: False
    c._unreachable_why = lambda x, y: " (across water — Surf)"              # a known cause: remembered
    sig = [("badges", 1)]
    c._sweep_sig = lambda: sig[0]
    c._sweep("Viridian Forest")
    first = len(tries)
    out = c._sweep("Viridian Forest")
    assert first and len(tries) == first and "still out of reach" in out       # same signature: not walked again
    sig[0] = ("badges", 2)                                                      # a new badge / HM / key item: try again
    c._sweep("Viridian Forest")
    assert len(tries) == 2 * first
    c._sweep_memo = {}
    c._unreachable_why = lambda x, y: ""                                        # no known cause (maybe the wrong floor): tried again next call
    c._sweep("Viridian Forest")
    c._sweep("Viridian Forest")
    assert len(tries) == 4 * first


def test_the_ss_anne_is_gated_once_it_has_sailed():
    from knowledge.gates import unmet_gates
    from knowledge.map_graph import route_to
    route = route_to((3, 5), (1, 4))
    sailed = unmet_gates(route, lambda req: req.kind != "flag_clear")
    assert sailed and "has sailed" in sailed[0][1].hint
    assert not unmet_gates(route, lambda req: True)


def test_enter_pocket_follows_map_edges_and_cut_trees_not_only_warps():
    c = AgentClient.__new__(AgentClient)
    state = {"map": (3, 33), "pos": (16, 11)}
    c.reader = SimpleNamespace(read_current_map=lambda: state["map"], read_player_pos=lambda: state["pos"], detect_context=lambda: None)
    steps = []

    def go_map(direction, dest=None, region=None):
        steps.append(("edge", direction))
        state["map"], state["pos"] = tuple(dest), ((10, 38) if dest == (3, 32) else (71, 6))
    c._go_to_map = go_map
    c._walk_to = lambda x, y: (steps.append(("walk", (x, y))), state.update(pos=(x, y)))
    c._advance_to_control = lambda tries=0: None
    assert c._enter_pocket(28, 6, "x") is True
    assert ("edge", "East") in steps and any(s[0] == "walk" for s in steps)


# ── swimmers: a trainer out on the water is approached across the water (Routes 19-21 hold ~19) ──────────────────────
def _approach_client(can_surf):
    pytest.importorskip("openai")
    from agent.lm_studio_client import AgentClient
    land = [[True, True, False, False, False], [True, True, False, False, False]]           # land on the left, open water on the right (x >= 2)
    sea = [[True] * 5 for _ in range(2)]
    c = AgentClient.__new__(AgentClient)
    pos = {"p": (0, 0)}
    c.tilemap = SimpleNamespace(refresh=lambda: None, passable_grid=lambda surf=False, levels=False: ((sea if surf else land), 5, 2))
    c.reader = SimpleNamespace(read_player_pos=lambda: pos["p"])
    c._can_surf = lambda: can_surf
    walked = []

    def walk_to(x, y):
        walked.append((x, y))
        pos["p"] = (x, y)
    c._walk_to = walk_to
    return c, walked


def test_a_swimmer_is_approached_over_the_water_when_the_party_can_surf():
    c, walked = _approach_client(True)
    assert c._approach_adjacent(3, 0) is True and walked == [(2, 0)]            # the trainer at (3,0): its only neighbours are water


def test_a_swimmer_stays_unreachable_without_surf():
    c, walked = _approach_client(False)
    assert c._approach_adjacent(3, 0) is False and walked == []


def test_land_neighbours_are_still_preferred():
    c, walked = _approach_client(True)
    assert c._approach_adjacent(2, 0) is True and walked == [(1, 0)]            # the shore tile before the water one
