"""Sweeping past obstacles (watched runs 2026-12-03/05): wandering trainers, trees far off screen, Route 15's upper path (in from Route 14), islands, and not re-walking what is out of reach."""
from types import SimpleNamespace

import pytest

pytest.importorskip("openai")
from agent.lm_studio_client import AgentClient  # noqa: E402
from agent.obstacles import Survey, island  # noqa: E402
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
    assert island({(4, 4)}, land, sea, W, H)
    big = [[True] * W for _ in range(H)]                                       # the mainland: no
    assert not island({(4, 4)}, big, sea, W, H, limit=20)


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


def _road_client(flags, level=34):
    """A client whose signature is the real one: four badges, no key items, story flags in `flags`."""
    g = Game()
    g.flags = flags
    c = _client(g)
    mon = SimpleNamespace(max_hp=40, hp_percent=1.0, nickname="Sparky", species_name="PIKACHU", species_id=25, level=level, move_ids=[84])
    c.reader.read_party = lambda: [mon]
    c.reader.read_badges = lambda: (4, 0b1111)
    c.reader.read_key_items = lambda: []
    return c, mon


def test_a_story_event_that_opens_a_road_clears_the_out_of_reach_list():
    """Run 20261223-004824: Route 16's Snorlax was caught, and three later sweeps still answered from memory that it was asleep, leaving 15 Cycling Road trainers unfought."""
    from knowledge.area_sweeps import AREAS
    from knowledge.gates import SNORLAX_REQ
    area = "Routes 16-18, Celadon (Cycling Road)"
    flags = {f for f, *_ in AREAS[area]["item_pos"]}                             # only the trainers are left
    c, _mon = _road_client(flags)
    asleep = SNORLAX_REQ[(3, 34)]
    asked = []
    c._gate_preview = lambda mp, pos=None: (asked.append(mp), None if c._gate_ok(asleep) else asleep.hint)[1]
    assert "still asleep" in c._sweep(area)
    asked.clear()
    again = c._sweep(area)
    assert "still out of reach" in again and not asked                           # nothing changed: answered from memory
    flags.add(asleep.value)                                                      # beaten, caught or fled from: it is gone
    c._sweep_route = lambda *a: ("wait", a[2], "on the way")                     # (the travel itself is not this test)
    out = c._sweep(area)
    assert "asleep" not in out and "still out of reach" not in out and "on the way" in out


def test_the_sweep_signature_follows_every_gate_the_router_knows():
    from knowledge.completion import NATIONAL_DEX_FLAG
    from knowledge.gates import all_reqs
    flags = set()
    c, mon = _road_client(flags, level=20)
    base = c._sweep_sig()
    assert base != (None,) and base == c._sweep_sig()                            # really computed, and stable
    for req in all_reqs():
        if req.kind in ("flag", "flag_clear"):
            flags.add(req.value)
            assert c._sweep_sig() != base, req.hint
            flags.clear()
    flags.add(NATIONAL_DEX_FLAG)                                                 # the Dunsparce Tunnel is dug out
    assert c._sweep_sig() != base
    flags.clear()
    mon.level = 21                                                               # Route 24's rival gate is a level
    assert c._sweep_sig() != base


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


# ── a target up a cave: a wild battle partway must not send the next call back out of the front door (watched run 2026-12-15, Mt. Ember) ──────────
def _ember_client(here, pos):
    c = AgentClient.__new__(AgentClient)
    c.reader = SimpleNamespace(read_current_map=lambda: here, read_player_pos=lambda: pos)
    return c


@pytest.mark.parametrize("here,pos", [((1, 98), (6, 6)), ((1, 99), (10, 28)), ((1, 100), (9, 4))])
def test_the_summit_path_is_on_the_way_to_the_ultra_ball(here, pos):
    assert _ember_client(here, pos)._pocket_is_ahead((1, 97), 13, 6)


@pytest.mark.parametrize("here,pos,mp", [((3, 45), (9, 85), (1, 97)),          # outdoors: go_to brings us to the mountain
                                         ((1, 97), (14, 30), (1, 97)),         # on the target's own map: the ordinary pocket walk
                                         ((1, 98), (6, 6), (3, 45))])          # a target outside the cave
def test_everywhere_else_travel_is_unchanged(here, pos, mp):
    assert not _ember_client(here, pos)._pocket_is_ahead(mp, 13, 6)


def test_a_sweep_resumed_inside_the_cave_keeps_climbing():
    from game.state import GameContext
    from knowledge.area_sweeps import AREAS
    g = Game()
    c = _client(g)
    area = "Kindle Road / Mt. Ember"
    g.flags = set(AREAS[area]["trainers"]) | (set(AREAS[area]["items"]) - {493})
    g.map, g.pos = (1, 98), (6, 6)
    c._completion_run = lambda: False
    c._go_to_map_tuple = lambda *a, **k: pytest.fail("walked back out of the cave")
    climbed = []

    def enter(x, y, call, mp=None):
        climbed.append((x, y, mp))
        g.ctx = GameContext.IN_BATTLE                                  # another wild Pokémon, one floor up
        return True
    c._enter_pocket = enter
    out = c._sweep(area)
    assert climbed == [(13, 6, (1, 97))] and "battle started" in out


def _rock_survey(rocks, knows=False):
    grid = [[True] * 7 if y == 1 else [False] * 7 for y in range(3)]                     # one corridor, the item at its east end
    reader = SimpleNamespace(read_player_pos=lambda: (0, 1), read_current_map=lambda: (3, 45), read_objects_by_gfx=lambda ids: [], read_boulder_tiles=lambda: [],
                             read_map_objects_by_gfx=lambda ids: rocks if Addr.OBJ_GFX_ROCK_SMASH in ids else [],
                             read_party=lambda: [SimpleNamespace(move_ids=[249] if knows else [33])], read_badges=lambda: (8, 0xFF))
    return Survey(reader, SimpleNamespace(passable_grid=lambda surf=False: (grid, 7, 3)))


def test_an_item_behind_a_rock_nobody_can_smash_says_so():
    why = _rock_survey([(3, 1)]).why((6, 1), solid=True)
    assert "Rock Smash rock at (3,1)" in why.text and "quest('rock_smash')" in why.text and why.lasting


def test_a_rock_the_party_can_smash_is_not_a_lasting_cause():
    assert not _rock_survey([(3, 1)], knows=True).why((6, 1), solid=True).lasting


@pytest.mark.parametrize("rocks", [[], [(3, 0)]])
def test_no_rock_cause_when_none_is_in_the_way(rocks):
    assert _rock_survey(rocks).why((6, 1), solid=True) is None
