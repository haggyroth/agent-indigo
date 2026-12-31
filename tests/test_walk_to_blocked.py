"""walk_to must route AROUND obstacles the tilemap can't see (#59 forest stall).

The ROM passability grid can't see everything that stops a step (solid object
events, ledges, cut trees). When a tap fails to move the player, walk_to marks
that tile blocked and replans around it instead of retrying the identical path.
These tests drive _walk_to against a simulated world (no emulator/LLM).
"""
import pytest

pytest.importorskip("openai")

from agent.lm_studio_client import AgentClient   # noqa: E402
from game.constants import Addr                   # noqa: E402
from game.state import GameContext                # noqa: E402

_DELTA = {"Up": (0, -1), "Down": (0, 1), "Left": (-1, 0), "Right": (1, 0)}


class FakeWorld:
    """Doubles as mgba + reader + tilemap. `grid[y][x]` is tilemap-passable;
    `mystery` tiles look passable but silently block the step (the hidden
    obstacle). Taps update the simulated player position."""
    decks = ramps = frozenset()           # no bridges on the test maps

    def is_surfing(self):
        return False

    def read32(self, _addr):
        return 0

    def __init__(self, grid, start, mystery=(), model_turning=False):
        self.grid = grid
        self.h, self.w = len(grid), len(grid[0])
        self.pos = start
        self.mystery = set(mystery)
        self.map = (1, 0)
        self.model_turning = model_turning   # Gen III turn-then-step
        self.facing = "Down"

    # reader interface
    def read_player_pos(self):
        return self.pos

    def read_current_map(self):
        return self.map

    def detect_context(self):
        return GameContext.OVERWORLD

    # tilemap interface
    def refresh(self):
        return True

    def passable_grid(self, surf=False):
        return [row[:] for row in self.grid], self.w, self.h

    def read_warps(self):
        return []

    def ledge_dir(self, x, y):
        return None

    # mgba interface
    def tap(self, mv):
        if self.model_turning and mv != self.facing:
            self.facing = mv             # first press only turns
            return
        self.facing = mv
        dx, dy = _DELTA.get(mv, (0, 0))
        nx, ny = self.pos[0] + dx, self.pos[1] + dy
        if (0 <= nx < self.w and 0 <= ny < self.h
                and self.grid[ny][nx] and (nx, ny) not in self.mystery):
            self.pos = (nx, ny)

    def tick(self, *a):
        pass

    def read8(self, *a):     # _npc_tiles: all object-event slots inactive
        return 0

    def read16(self, *a):
        return 0


class LoadingWorld(FakeWorld):
    """Models a just-warped map that hasn't finished loading: passable_grid()
    returns a tiny STALE grid (on which the real player position is out of bounds)
    until enough ticks pass, then the true grid appears — the #81 forest-entry bug."""
    def __init__(self, grid, start, stale_for=2):
        super().__init__(grid, start)
        self.ticks = 0
        self.stale_for = stale_for

    def tick(self, *a):
        self.ticks += 1

    def passable_grid(self, surf=False):
        if self.ticks < self.stale_for:
            return [[True, True], [True, True]], 2, 2      # stale 2x2
        return super().passable_grid()


def _client(world):
    c = AgentClient.__new__(AgentClient)
    c.mgba = world
    c.reader = world
    c.tilemap = world
    return c


def _open(w, h):
    return [[True] * w for _ in range(h)]


def test_walk_to_straight_path_no_obstacle():
    world = FakeWorld(_open(5, 5), start=(0, 0))
    msg = _client(world)._walk_to(4, 4)
    assert world.pos == (4, 4), msg
    assert "Arrived" in msg


def test_walk_to_completes_path_with_turns_no_false_block():
    # With the Gen III turn-then-step rule modelled, an L-shaped path changes
    # direction; walk_to must press twice at each corner and NOT mistake the turn
    # for a blocked tile (the forest/gate stall regression).
    world = FakeWorld(_open(4, 4), start=(0, 0), model_turning=True)
    msg = _client(world)._walk_to(3, 3)
    assert world.pos == (3, 3), msg
    assert "Arrived" in msg


def test_walk_to_routes_around_hidden_obstacle():
    # Open 5x5, but a hidden obstacle sits on the straight-down path at (0,2).
    # walk_to must detour (via column x=1) and still reach the goal.
    world = FakeWorld(_open(5, 5), start=(0, 0), mystery={(0, 2)})
    msg = _client(world)._walk_to(0, 4)
    assert world.pos == (0, 4), msg
    assert "Arrived" in msg


def test_walk_to_waits_for_stale_grid_after_warp():
    # Player is at (4,4) but the map just changed and passable_grid() still returns
    # the previous (tiny) grid, on which (4,4) is out of bounds. walk_to must NOT
    # declare "no path" — it should settle until the real 5x5 grid loads, then walk.
    world = LoadingWorld(_open(5, 5), start=(4, 4), stale_for=2)
    msg = _client(world)._walk_to(0, 0)
    assert world.pos == (0, 0), msg
    assert "Arrived" in msg


def test_walk_to_gives_up_when_truly_blocked_without_hanging():
    # 1-wide corridor (only x=0 passable) with a hidden obstacle at (0,2) and no
    # detour. walk_to must terminate with a stopped/no-path message, not loop.
    grid = [[x == 0 for x in range(3)] for _ in range(5)]   # only column 0 open
    world = FakeWorld(grid, start=(0, 0), mystery={(0, 2)})
    msg = _client(world)._walk_to(0, 4)
    assert world.pos != (0, 4)
    assert ("Stopped" in msg) or ("No walkable path" in msg)
    assert world.pos[1] <= 2      # got no further than the obstacle


class MenuThenOverworld(FakeWorld):
    """Lingering post-battle/dialog state: detect_context() reports IN_MENU and the
    D-pad is absorbed (no movement) until `menu_taps` presses have gone in (the A-mash
    from _advance_to_control), after which control returns to OVERWORLD. Models the
    Poké Center / Mt. Moon stall where walk_to used to sit in place forever."""
    def __init__(self, grid, start, menu_taps=3):
        super().__init__(grid, start)
        self.menu_taps = menu_taps
        self.presses = 0

    def detect_context(self):
        return GameContext.OVERWORLD if self.presses >= self.menu_taps else GameContext.IN_MENU

    def tap(self, mv):
        self.presses += 1
        if self.presses < self.menu_taps:
            return                       # menu absorbs the input — player can't move
        super().tap(mv)

    def read_range(self, _addr, n):
        return bytes(n)                  # no task asks anything: a plain menu, not a question


def test_walk_to_regains_control_from_lingering_menu():
    # walk_to called while still IN_MENU (post-heal / post-battle) must clear the state
    # and then reach the target, not stall in place (the Poké Center / Mt. Moon stall).
    world = MenuThenOverworld(_open(5, 5), start=(0, 0), menu_taps=3)
    msg = _client(world)._walk_to(4, 4)
    assert world.pos == (4, 4), msg
    assert "Arrived" in msg


class CountingWorld(FakeWorld):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.taps = 0

    def tap(self, mv):
        self.taps += 1
        super().tap(mv)


def test_a_goal_that_is_a_wall_stops_after_one_bump_instead_of_sixteen_replans():
    """A Mart's counter (2,4) is a wall; the customer stands at (2,5) and talks across it. walk_to((2,4)) used to replan at the wall on all 16 attempts — 32 bumped presses per visit (watched on
    every standard Mart: Vermilion, Cerulean, Pewter, Route 8). Now: one try, then it reports where it stopped."""
    grid = _open(5, 7)
    grid[4][2] = False                                         # the counter
    world = CountingWorld(grid, start=(2, 6), model_turning=True)
    msg = _client(world)._walk_to(2, 4)
    assert world.pos == (2, 5)
    assert msg == "Stopped at (2,5) while heading to (2,4)."
    assert world.taps <= 6, world.taps                         # 1 up to (2,5), then at most a turn + a step into the counter (it was 33)


def test_a_passable_goal_blocked_by_something_unseen_is_still_retried():
    grid = _open(3, 5)
    world = CountingWorld(grid, start=(1, 0), mystery={(1, 3)})
    _client(world)._walk_to(1, 3)
    assert world.taps > 6                                      # an NPC / hidden obstacle on a WALKABLE goal may move: the retries stay


class ScriptAsks(FakeWorld):
    """A trigger tile starts a scene that ends in a Yes/No box, as with Three Island's bikers. `presses` lists every button that went in once the box or its text was up: there must
    be no direction among them (the Running Shoes' B answers NO) and no A on the box (it answers YES)."""
    def __init__(self, grid, start, trigger=None, asking=False):
        super().__init__(grid, start)
        self.trigger, self.presses = trigger, []
        self.state = GameContext.IN_MENU if asking else GameContext.OVERWORLD

    def detect_context(self):
        return self.state

    def trainer_approaching(self):
        return False

    def read_range(self, addr, n):
        raw = bytearray(n)
        if addr == Addr.TASKS_BASE and self.state == GameContext.IN_MENU:
            raw[0:5] = (0x0809CE29).to_bytes(4, "little") + bytes([1])          # the script's Yes/No task
        return bytes(raw)

    def tap(self, mv):
        if self.state != GameContext.OVERWORLD:
            self.presses.append(mv)
            if self.state == GameContext.DIALOG_OPEN and mv == "A":
                self.state = GameContext.IN_MENU                              # the text ends in its question
            return
        super().tap(mv)
        if self.pos == self.trigger:
            self.state = GameContext.DIALOG_OPEN


def test_walk_to_leaves_a_question_that_is_already_up_alone():
    world = ScriptAsks(_open(5, 5), start=(2, 4), asking=True)
    msg = _client(world)._walk_to(2, 0)
    assert "answer_prompt" in msg and world.presses == [] and world.pos == (2, 4)


def test_walk_to_stops_at_a_scripts_question_instead_of_answering_it():
    world = ScriptAsks(_open(1, 5), start=(0, 4), trigger=(0, 2))
    client = _client(world)
    first = client._walk_to(0, 0)
    assert "dialog opened" in first and world.presses == []
    second = client._walk_to(0, 0)                              # walking on presses through the text, and stops at the box
    assert "answer_prompt" in second, second
    assert world.presses == ["A"] and world.pos == (0, 2) and world.state == GameContext.IN_MENU
