"""The press tracer (game/press_trace.py): classification, counting, restoring the client, and the per-tool cost in the run log. No emulator."""
import pytest

from game.press_trace import PressTracer, classify, longest_run, rle, summarize, wasted

DELTA = {"Up": (0, -1), "Down": (0, 1), "Left": (-1, 0), "Right": (1, 0)}


class World:
    """mgba + reader: a turn-then-step player on a field with a wall at x=3; A opens a text box on the first press (the screen changes), later ones change nothing."""
    def __init__(self):
        self.pos, self.face, self.ctx, self.screen, self.map = (1, 1), "Down", "OVERWORLD", 0, (3, 0)
        self.press_count = self.frame_count = 0
        self.a_presses = 0

    # reader
    def read_player_pos(self):
        return self.pos

    def read_player_facing(self):
        return self.face

    def read_current_map(self):
        return self.map

    def detect_context(self):
        return type("C", (), {"name": self.ctx})()

    # mgba
    def run_frames(self, n):
        self.frame_count += n

    def tap(self, b):
        self.press_count += 1
        self.run_frames(16)
        if b in DELTA:
            if b != self.face:
                self.face = b
                return
            dx, dy = DELTA[b]
            nx, ny = self.pos[0] + dx, self.pos[1] + dy
            if nx != 3:
                self.pos = (nx, ny)
        elif b == "A":
            self.a_presses += 1
            if self.a_presses == 1:
                self.screen += 1                     # a text box appears

    def run_step(self, b):
        self.tap(b)                                  # a press inside another press: counted once

    def hold(self, b, d):
        self.tap(b)


def _t(world):
    return PressTracer(world, world, fingerprint=lambda: world.screen)


def test_each_press_is_classified_by_what_it_changed():
    w = World()
    with _t(w) as t:
        t.label = "walk"
        w.tap("Right")                               # facing Down: only turns
        w.tap("Right")                               # steps to (2,1)
        w.tap("Right")                               # steps to (3,1)? no: x=3 is a wall -> bump
        w.tap("Right")                               # still a wall
        w.tap("A")                                   # opens a text box: act
        w.tap("A")                                   # nothing changes: dropped
    assert [r["cls"] for r in t.rows] == ["turn", "move", "bump", "bump", "act", "noop"]
    assert [r["button"] for r in t.rows] == ["Right"] * 4 + ["A", "A"]
    assert all(r["label"] == "walk" for r in t.rows)
    s = summarize(t.rows)
    assert s["presses"] == 6 and s["frames"] == 96 and s["classes"] == {"turn": 1, "move": 1, "bump": 2, "act": 1, "noop": 1} and s["buttons"] == {"Right": 4, "A": 2}
    assert wasted(t.rows) == 3 and longest_run(t.rows) == 2


def test_the_counters_agree_with_the_trace():
    """The client's own press_count (what the run log records per tool call) equals the tracer's row count."""
    w = World()
    with _t(w) as t:
        for b in ("Up", "Up", "A", "Left"):
            w.tap(b)
        w.run_step("Down")
    assert w.press_count == len(t.rows) == 5


def test_a_press_made_inside_another_is_one_press_and_close_restores_the_client():
    w = World()
    original = w.tap
    t = _t(w)
    assert w.tap != original                          # wrapped
    w.run_step("Down")                                # run_step calls tap: one row, not two
    t.close()
    assert len(t.rows) == 1 and w.tap == original and t.frames == 16


def test_a_press_while_not_on_the_field_is_an_act_and_a_screen_change_alone_is_a_probable_bump():
    before = dict(map=(3, 0), pos=(1, 1), face="Up", ctx="IN_MENU", fp=1)
    assert classify("Down", before, dict(before)) == "act"
    field = dict(before, ctx="OVERWORLD")
    assert classify("Up", field, dict(field, fp=2)) == "bump?"
    assert classify("Up", field, dict(field)) == "bump"


def test_the_timeline_compresses_runs():
    w = World()
    with _t(w) as t:
        for _ in range(5):
            w.tap("Right")                            # one turn, one step, three bumps
    lines = rle(t.rows)
    assert len(lines) == 3 and "x3" in lines[2] and "bump" in lines[2]


def test_the_cost_of_a_tool_call_reaches_the_run_log():
    pytest.importorskip("openai")
    from agent.lm_studio_client import AgentClient
    c = AgentClient.__new__(AgentClient)
    w = World()
    c.mgba = w
    assert c._cost() == (0, 0)
    w.tap("A")
    w.tap("A")
    assert c._cost() == (2, 32)
    events = []
    c.run_log = type("L", (), {"event": lambda self, *a, **k: events.append((a, k)), "dir": None, "t0": 0})()
    c.reader = type("R", (), {"read_state": lambda self: (_ for _ in ()).throw(RuntimeError("no state"))})()
    c._failure_shot = lambda name, result: ""
    c._stall_snapshot = lambda name, result: ""
    c._log_tool("shop", "{}", "Bought 1× Potion", 1.5, cost=(90, 1232))
    assert events[0][0] == ("tool",) and events[0][1]["presses"] == 90 and events[0][1]["frames"] == 1232
    c._log_tool("shop", "{}", "ok", 1.0)                                           # no cost given: the old record shape
    assert "presses" not in events[1][1]
    c.mgba = object()                                                              # a client that does not count
    assert c._cost() == (0, 0)
