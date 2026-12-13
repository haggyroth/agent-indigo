"""Routing through Cerulean Cave and Icefall Cave (pure): a search over (floor, tile) across ladders, holes in thin ice, ice slides, ledges, water and raised ground.

knowledge.cave_data (generated from the decomp) gives the floors. `leg` answers only the next thing to do — take this ladder, or drop through that ice — because the walker crosses a single floor by
itself; the caller does it, looks again and asks again, so a battle or a dropped press only costs a re-plan. Water counts as walkable (the caller has Surf), rocks too (walk_to smashes them)."""
from collections import deque

from knowledge.cave_data import CAVES, FLOORS

_STEPS = (("Up", 0, -1), ("Down", 0, 1), ("Left", -1, 0), ("Right", 1, 0))


def cave_of(floor) -> str | None:
    return next((name for name, maps in CAVES.items() if tuple(floor) in maps), None)


def entrance(cave: str) -> tuple:
    return CAVES[cave][0]


def way_out(cave: str) -> tuple:
    """The door out of the cave: a tile on the entrance floor."""
    return FLOORS[entrance(cave)]["exits"][0]


def _height(floor, x: int, y: int) -> str:
    rows = FLOORS[floor]["rows"]
    return rows[y][x] if 0 <= y < len(rows) and 0 <= x < len(rows[0]) else "#"


def _joins(a: str, b: str) -> bool:
    """The game's elevation rule between neighbours: same height, or one is a stair / universal tile; water and ground floor join (Surf)."""
    return a == b or a in "0f" or b in "0f" or {a, b} == {"1", "3"}


def _moves(floor, x: int, y: int, broken: frozenset = frozenset()):
    """(state after one press, the transition it is: None for plain walking) for each direction. `broken` = {(floor, tile)} of thin ice already cracked: the next step there falls."""
    f = FLOORS[floor]
    here = _height(floor, x, y)
    for button, dx, dy in _STEPS:
        nxt = (x + dx, y + dy)
        if nxt in f["warps"]:
            dest, tile = f["warps"][nxt]
            yield (dest, *tile), ("warp", floor, nxt, button)
        elif nxt in f["ledges"]:
            land = (nxt[0] + dx, nxt[1] + dy)
            if f["ledges"][nxt] == button and _height(floor, *land) != "#":
                yield (floor, *land), None
        elif nxt in f["cracked"] or (floor, nxt) in broken:   # it gives way at once
            if f["below"]:
                yield (f["below"], *nxt), ("drop", floor, (x, y), button)
        elif nxt in f["thin"]:                               # it holds one step and gives way on the second: walk over it, or drop through it
            yield (floor, *nxt), None
            if f["below"]:
                yield (f["below"], *nxt), ("drop", floor, (x, y), button)
        elif (there := _height(floor, *nxt)) != "#" and _joins(here, there):
            cur = nxt
            while cur in f["ice"]:                          # sliding: on until a plain tile, or the next one is shut
                on = (cur[0] + dx, cur[1] + dy)
                if on in f["warps"] or on in f["thin"] or on in f["cracked"] or _height(floor, *on) == "#":
                    break
                cur = on
            yield (floor, *cur), None


def leg(floor, pos, goal_floor, goal, broken=frozenset()) -> tuple | None:
    """The first transition on the shortest way from (floor, pos) to a tile beside `goal` on `goal_floor`: ("warp", floor, ladder tile, button) or ("drop", floor, tile to stand on, button);
    () when walking on this floor gets there; None when nothing does. `broken`: the thin ice the game has cracked so far (it heals when the floor is left)."""
    goal_floor, floor = tuple(goal_floor), tuple(floor)
    if floor not in FLOORS or goal_floor not in FLOORS:
        return None
    stands = {(goal_floor, goal[0] + dx, goal[1] + dy) for _b, dx, dy in _STEPS}
    start = (floor, pos[0], pos[1], False)                  # the flag: the way has left this floor, so its cracked ice has healed
    first = {start: ()}
    queue = deque([start])
    broken = frozenset(broken)
    while queue:
        node = queue.popleft()
        if node[:3] in stands:
            return first[node]
        for state, transition in _moves(*node[:3], broken=frozenset() if node[3] else broken):
            state = (*state, node[3] or state[0] != floor)
            if state not in first:
                first[state] = first[node] or (transition or ())
                queue.append(state)
    return None
