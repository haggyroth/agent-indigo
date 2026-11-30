"""Press-level tracer: what every button press of a driver actually did (the press-waste audit of 2026-11-29 was done with this).

`PressTracer` wraps the emulator client's input primitives (`tap`, `run_step`, `hold`) and `run_frames`, and records for each press: the label it belongs to (usually a tool call), the button,
the map / position / facing / context before and after, a screen fingerprint before and after, and the frames it took. Each press is then classified:

  move   a direction press that changed the position (or the map)
  turn   a direction press that only changed the facing (Gen III: the first press toward a new direction turns, it does not walk)
  bump   a direction press with the SAME facing that changed nothing — position, map, context, screen: the player walked into something
  bump?  the same, but the screen moved a little (an NPC walked by): probably a bump
  noop   an A / B / Start press that changed nothing visible (the game dropped it)
  act    anything else (an A / B that opened, advanced or closed something; a press during a transition)

It reads memory only (position, facing, context, the frame buffer): it never calls a driver's own helpers, several of which press keys themselves (`MenuDriver.choice_live`,
`_buy_list_interactive` probe with Down / Up) and would contaminate the trace.

    t = PressTracer(client, reader); t.label = "shop"; ...drive...; t.close()
    print(t.summary()); print("\\n".join(rle(t.rows)))

The fingerprint needs the compiled binding (it samples the frame buffer); pass `fingerprint=` to run without it (the unit tests do).
"""
from __future__ import annotations

import json
from typing import Callable

DIRECTIONS = ("Up", "Down", "Left", "Right")


def _default_fingerprint(mgba) -> int:
    """A sparse hash of the frame buffer (every 97th byte): cheap, and blind to nothing a text box or a fade can do."""
    try:
        from game.mgba_core import ffi
        buf = ffi.buffer(mgba._video, mgba._video_bytes)
        return hash(tuple(buf[i] for i in range(0, mgba._video_bytes, 97)))
    except Exception:
        return 0


class PressTracer:
    def __init__(self, mgba, reader, fingerprint: Callable | None = None):
        self.m, self.r = mgba, reader
        self.fingerprint = fingerprint or (lambda: _default_fingerprint(mgba))
        self.rows: list[dict] = []
        self.label = ""
        self.frames = 0
        self.idle_waits = 0
        self._depth = 0
        self._orig = {n: getattr(mgba, n) for n in ("tap", "run_step", "hold", "run_frames", "wait_until_idle") if hasattr(mgba, n)}
        mgba.run_frames = self._run_frames
        if "tap" in self._orig:
            mgba.tap = lambda b: self._press("tap", b, self._orig["tap"])
        if "run_step" in self._orig:
            mgba.run_step = lambda b: self._press("run", b, self._orig["run_step"])
        if "hold" in self._orig:
            mgba.hold = lambda b, d: self._press("hold", b, lambda bb: self._orig["hold"](bb, d))
        if "wait_until_idle" in self._orig:
            mgba.wait_until_idle = self._wait_idle

    def close(self) -> None:
        """Put the client's methods back."""
        for name, fn in self._orig.items():
            setattr(self.m, name, fn)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    # ── recording ─────────────────────────────────────────────────────────────
    def _run_frames(self, n):
        self.frames += n
        return self._orig["run_frames"](n)

    def _wait_idle(self, *a, **k):
        self.idle_waits += 1
        return self._orig["wait_until_idle"](*a, **k)

    def snapshot(self) -> dict:
        r = self.r
        try:
            facing = r.read_player_facing()
            return dict(map=tuple(r.read_current_map()), pos=tuple(r.read_player_pos()), face=facing, ctx=r.detect_context().name, fp=self.fingerprint())
        except Exception as e:                                           # a map still loading
            return dict(map=None, pos=None, face=None, ctx=f"ERR {type(e).__name__}", fp=self.fingerprint())

    def _press(self, kind: str, button: str, fn: Callable) -> None:
        if self._depth:                                                  # a press made inside another (run_step calling tap): one press
            return fn(button)
        self._depth += 1
        try:
            before, f0 = self.snapshot(), self.frames
            fn(button)
            after = self.snapshot()
        finally:
            self._depth -= 1
        self.rows.append(dict(i=len(self.rows), label=self.label, kind=kind, button=button, frames=self.frames - f0, before=before, after=after, cls=classify(button, before, after)))

    # ── reporting ─────────────────────────────────────────────────────────────
    def summary(self, start: int = 0, end: int | None = None) -> dict:
        return summarize(self.rows[start:end])

    def dump(self, path) -> None:
        with open(path, "w") as f:
            json.dump(dict(rows=self.rows), f, default=str)


def classify(button: str, before: dict, after: dict) -> str:
    moved = after["map"] != before["map"] or after["pos"] != before["pos"]
    on_field = after["ctx"] == before["ctx"] == "OVERWORLD"
    if button in DIRECTIONS:
        if moved:
            return "move"
        if on_field and after["face"] != before["face"]:
            return "turn"
        if on_field:
            return "bump" if after["fp"] == before["fp"] else "bump?"
        return "act"
    if after["fp"] == before["fp"] and after["ctx"] == before["ctx"] and not moved:
        return "noop"
    return "act"


def summarize(rows: list[dict]) -> dict:
    """Press and frame totals, by class and by button."""
    classes: dict[str, int] = {}
    buttons: dict[str, int] = {}
    for r in rows:
        classes[r["cls"]] = classes.get(r["cls"], 0) + 1
        buttons[r["button"]] = buttons.get(r["button"], 0) + 1
    return dict(presses=len(rows), frames=sum(r["frames"] for r in rows), classes=classes, buttons=buttons)


def wasted(rows: list[dict]) -> int:
    """Presses that did nothing: bumps and dropped keys."""
    return sum(1 for r in rows if r["cls"] in ("bump", "bump?", "noop"))


def longest_run(rows: list[dict], classes=("bump", "bump?")) -> int:
    """The longest stretch of consecutive presses of the given classes (the 32 Ups into a Mart counter were one run of 32)."""
    best = cur = 0
    for r in rows:
        cur = cur + 1 if r["cls"] in classes else 0
        best = max(best, cur)
    return best


def rle(rows: list[dict]) -> list[str]:
    """A compressed timeline: consecutive presses with the same button, class, kind and contexts become one line with a count."""
    out: list[str] = []
    cur = None
    for r in rows:
        key = (r["button"], r["cls"], r["kind"], (r["before"]["ctx"] or "")[:5], (r["after"]["ctx"] or "")[:5])
        if cur and cur["key"] == key:
            cur["n"] += 1
            cur["pos"] = r["after"]["pos"]
            cur["frames"] += r["frames"]
        else:
            if cur:
                out.append(_line(cur))
            cur = dict(key=key, n=1, i=r["i"], pos=r["after"]["pos"], frames=r["frames"], map=r["before"]["map"])
    if cur:
        out.append(_line(cur))
    return out


def _line(c: dict) -> str:
    b, cls, kind, c0, c1 = c["key"]
    return f"{c['i']:5d} x{c['n']:<3d} {b:5s} {cls:6s} {kind:4s} {c0}->{c1} at {c['pos']} map {c['map']} ({c['frames']}f)"
