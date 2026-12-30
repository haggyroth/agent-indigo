"""quest('rematch') against a fake game (#367): the VS Seeker state reader, and what the driver picks, hands back and refuses."""
from types import SimpleNamespace

import pytest

from game.constants import Addr
from game.memory_reader import LeafGreenReader
from game.state import GameContext

pytest.importorskip("openai")
from agent.lm_studio_client import AgentClient  # noqa: E402

SB1 = 0x02025000


class Mem:
    """Just enough client for read_vs_seeker / read_objects_by_local."""
    def __init__(self, steps=0, table=None, objs=()):
        self.steps, self.table, self.objs = steps, dict(table or {}), list(objs)

    def read32(self, a):
        return SB1 if a == Addr.SAVEBLOCK1_PTR else 0

    def read16(self, a):
        return self.steps if a == SB1 + Addr.VSSEEKER_STEPS_OFFSET else 0

    def read_range(self, a, n):
        if a == SB1 + Addr.VSSEEKER_TABLE_OFFSET:
            raw = bytearray(n)
            for k, v in self.table.items():
                raw[k] = v
            return bytes(raw)
        raw = bytearray(n)
        for i, (loc, x, y, player) in enumerate(self.objs):
            o = i * Addr.OBJECT_EVENT_STRIDE
            raw[o] = 1
            raw[o + 2] = 1 if player else 0
            raw[o + 0x10:o + 0x12] = (x + Addr.OBJECT_COORD_OFFSET).to_bytes(2, "little")
            raw[o + 0x12:o + 0x14] = (y + Addr.OBJECT_COORD_OFFSET).to_bytes(2, "little")
            raw[o + Addr.OBJECT_LOCALID_OFFSET] = loc
        return bytes(raw)


def _reader(mem):
    r = LeafGreenReader.__new__(LeafGreenReader)
    r.client = mem
    r._valid_ewram_ptr = lambda p: p == SB1
    return r


def test_the_state_reader_splits_the_counter_and_lists_the_table():
    st = _reader(Mem(steps=37 | (12 << 8), table={5: 2, 9: 1})).read_vs_seeker()
    assert st == {"bag_steps": 37, "charge_steps": 12, "ready": {5: 2, 9: 1}}


def test_the_object_reader_keys_npcs_by_local_id_and_leaves_the_player_out():
    got = _reader(Mem(objs=[(3, 20, 9, False), (0xFF, 22, 10, True)])).read_objects_by_local()
    assert got == {3: (20, 9)}


def _client(have_item=True, ctx=GameContext.OVERWORLD, state=None):
    c = AgentClient.__new__(AgentClient)
    st = state or {"bag_steps": 100, "charge_steps": 0, "ready": {}}
    c.reader = SimpleNamespace(read_flag=lambda f: False, read_key_items=lambda: [362] if have_item else [], detect_context=lambda: ctx,
                               read_vs_seeker=lambda: st, vs_seeker_allowed=lambda: True, read_current_map=lambda: (3, 21), read_objects_by_local=lambda: {}, read_party=lambda: [])
    c.mgba = SimpleNamespace(tap=lambda b: None, tick=lambda n=1: None)
    return c


def test_without_the_item_it_says_where_to_get_it():
    out = _client(have_item=False)._rematch("")
    assert "no VS Seeker" in out and "Vermilion" in out and "REMATCHES:" in out


def test_status_reports_charge_and_flagged_trainers_without_acting():
    out = _client(state={"bag_steps": 60, "charge_steps": 30, "ready": {4: 1}})._rematch("status")
    assert "40 more steps" in out and "1 trainer(s) are flagged" in out and "70 steps" in out


def test_it_refuses_off_the_open_field():
    assert "open field" in _client(ctx=GameContext.IN_MENU)._rematch("")


def test_quest_routes_rematch_to_the_driver():
    c = _client()
    c._rematch = lambda arg="": f"driver:{arg}"
    assert c._quest_tool("rematch status") == "driver:status"


@pytest.mark.parametrize("kind,here,ok", [(1, (3, 1), True), (3, (3, 21), True), (4, (1, 1), False), (8, (9, 1), False), (3, (1, 0), False), (3, (1, 97), False)])
def test_the_vs_seeker_works_on_routes_and_in_towns_only(kind, here, ok):
    r = _reader(SimpleNamespace(read8=lambda a: kind if a == Addr.MAP_HEADER + Addr.MAP_HEADER_TYPE else 0))
    r.read_current_map = lambda: here
    assert r.vs_seeker_allowed() is ok


def test_indoors_it_says_so_and_names_where_to_go_without_touching_the_bag():
    c = _client()
    c.reader.vs_seeker_allowed, c.reader.read_current_map = (lambda: False), (lambda: (5, 4))
    c.reader.read_flag = lambda f: f in (1369, 0x292)                    # Youngster Ben of Route 3, beaten once
    c._use_vs_seeker = lambda *a: pytest.fail("the item was used")
    out = c._rematch("")
    assert "does not work in Viridian City Pokémon Center" in out and "Route 3 (1)" in out and "nobody" not in out


def test_a_refused_item_leaves_no_menu_open():
    c = _client(state={"bag_steps": 100, "charge_steps": 0, "ready": {}})
    shut = []
    c.reader.detect_context = lambda: GameContext.OVERWORLD if shut else GameContext.IN_MENU
    c._menu_driver = SimpleNamespace(open_menu=lambda name: "Bag screen open", close_menus=lambda: shut.append(1))
    c._bag_pocket_open = c._bag_cursor_to = lambda *a, **k: True
    c._advance_to_control = lambda tries=10: None
    assert "would not let" in c._use_vs_seeker() and shut


# ── charging the battery: pace on tiles that are really free (a run pressed into the trainer it had just beaten 1,664 times) ──

class Ground:
    """A fake field for the charging walk: open floor except `walls`, people on `npcs`, unseen blockers on `invisible`, water at x >= `water_from`."""
    def __init__(self, at=(5, 5), npcs=(), walls=(), warps=(), invisible=(), water_from=None, surfing=False):
        self.at, self.npcs, self.walls, self.warps, self.invisible = at, set(npcs), set(walls), list(warps), set(invisible)
        self.water_from, self.surfing, self.steps, self.tried = water_from, surfing, 0, []

    def grid(self, surf=False):
        def floor(x, y):
            water = self.water_from is not None and x >= self.water_from
            return (x, y) not in self.walls and (surf or not water)
        return [[floor(x, y) for x in range(12)] for y in range(12)], 12, 12

    def walk(self, x, y):
        self.tried.append((x, y))
        assert abs(x - self.at[0]) + abs(y - self.at[1]) == 1, "the charging walk only ever takes one step"
        if (x, y) not in self.npcs | self.walls | self.invisible:
            self.at, self.steps = (x, y), self.steps + 1
        return ""


def _charger(ground, bag_steps=0):
    c = _client()
    state = lambda: {"bag_steps": min(100, bag_steps + ground.steps), "charge_steps": 0, "ready": {}}      # noqa: E731
    c.reader.read_vs_seeker, c.reader.read_player_pos, c.reader.is_surfing = state, (lambda: ground.at), (lambda: ground.surfing)
    c.tilemap = SimpleNamespace(refresh=lambda: None, passable_grid=ground.grid, read_warps=lambda: ground.warps)
    c._npc_tiles, c._walk_to = (lambda: set(ground.npcs)), ground.walk
    return c


def test_charging_never_steps_into_the_trainer_standing_beside_us():
    ground = Ground(npcs={(6, 5)})                                    # east, the first tile it looks at
    assert _charger(ground)._rematch_charge(100) == 100
    assert (6, 5) not in ground.tried and len(ground.tried) == 100


def test_charging_tries_another_tile_when_a_step_fails():
    ground = Ground(invisible={(6, 5)})
    assert _charger(ground, bag_steps=90)._rematch_charge(10) == 10
    assert ground.tried.count((6, 5)) == 1


def test_charging_leaves_doors_alone():
    ground = Ground(warps=[(6, 5)])
    _charger(ground, bag_steps=90)._rematch_charge(10)
    assert ground.tried and (6, 5) not in ground.tried


def test_charging_while_surfing_stays_on_the_water():
    ground = Ground(at=(5, 5), water_from=5, surfing=True)            # the shore is just west of us
    assert _charger(ground, bag_steps=80)._rematch_charge(20) == 20
    assert all(x >= 5 for x, _y in ground.tried)


def test_boxed_in_it_gives_up_and_does_not_ask_to_be_called_again():
    ground = Ground(npcs={(6, 5)}, walls={(4, 5), (5, 4), (5, 6)})
    out = _charger(ground)._rematch("")
    assert not ground.tried
    assert "couldn't take a step" in out and "walk_to an open spot" in out and "walked 0 steps" not in out
