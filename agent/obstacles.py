"""What stands between the player and a tile, and what it takes to get past it.

One answer for everybody who has to say "I can't get there" — walk_to, pick_up_items, the sweeps and the observation. The game shows a boulder, a Cut tree, a rock or water; the tools used to say
only "couldn't reach the item at (11,5)" (about 170 times in the kept logs), and the model walked round the same boulder until its budget ran out.

The test is "would the way be open if this were gone?": the map is flooded from the player with every obstacle shut, then with one kind opened, then two, then all of them."""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from itertools import combinations

from agent.skills.base import log_once
from game.constants import Addr
from knowledge.gym_pads import SABRINA_PADS, SAFFRON_GYM, plan
from knowledge.map_graph import node_for, route_to
from knowledge.places import place_name

_STEPS = (("Up", 0, -1), ("Down", 0, 1), ("Left", -1, 0), ("Right", 1, 0))
SIDES = tuple((dx, dy) for _n, dx, dy in _STEPS)


@dataclass(frozen=True)
class Kind:
    name: str
    move: str                       # the field move that opens it
    move_id: int
    badge_bit: int
    badge: str
    hm: str
    quest: str                      # the quest that gives the HM
    does: str                       # what the walker does about it once the party can


KINDS = {
    "boulder": Kind("Strength boulder", "Strength", 70, 3, "Rainbow", "HM04", "strength", "walk_to and pick_up_items push it aside for you"),
    "tree": Kind("Cut tree", "Cut", 15, 1, "Cascade", "HM01", "cut", "walk_to cuts it for you"),
    "rock": Kind("Rock Smash rock", "Rock Smash", 249, 5, "Marsh", "HM06", "rock_smash", "walk_to breaks it for you"),
    "water": Kind("water", "Surf", 57, 4, "Soul", "HM03", "surf", "walk_to surfs across for you"),
}


# Floors whose ways open by a puzzle the ground does not show: what does it.
_PUZZLE_FLOORS = {
    **{(1, m): "a closed card-key door is in the way: quest('silph_co') gets the Card Key and opens them" for m in range(48, 58)},
    **{(1, m): "a closed barrier is in the way: the Mansion's statue switches open and shut them (quest('pokemon_mansion') works them)" for m in range(59, 63)},
    **{(1, m): "this floor opens with its boulder puzzle: quest('victory_road') plans every push" for m in range(39, 42)},
}


# Someone who stands on a tile worth reaching: when it becomes free.
_STANDS_ON = {((5, 1), (2, 2)): "Giovanni stands on (2,2) itself; he leaves the gym for good once you beat him (challenge_leader())"}


def _puzzle(here: tuple) -> str:
    return _PUZZLE_FLOORS.get(tuple(here), "")


@dataclass(frozen=True)
class Blocked:
    text: str                       # why, ready to follow "couldn't reach …"
    lasting: bool                   # True: nothing changes until the party gains a move or a badge
    opens: bool = False             # True: the walker has not tried yet and can open it itself


def missing(kind: Kind, reader) -> str:
    """What the party lacks to get past `kind`: '' when nothing."""
    lacks = []
    if not any(kind.move_id in (p.move_ids or []) for p in reader.read_party()):
        lacks.append(f"a Pokémon that knows {kind.move} (teach_move('{kind.hm}'); quest('{kind.quest}') if you don't have {kind.hm} yet)")
    if not reader.read_badges()[1] >> kind.badge_bit & 1:
        lacks.append(f"the {kind.badge} Badge")
    return " and ".join(lacks)


def obstacle_tiles(reader) -> dict[str, set]:
    """{kind: tiles} of this map's boulders (where they stand now), Cut trees and rocks, on screen or not."""
    return {"boulder": set(reader.read_boulder_tiles()),
            "tree": set(reader.read_map_objects_by_gfx([Addr.OBJ_GFX_CUT_TREE])) | set(reader.read_objects_by_gfx([Addr.OBJ_GFX_CUT_TREE])),
            "rock": set(reader.read_map_objects_by_gfx([Addr.OBJ_GFX_ROCK_SMASH]))}


def flood(start, passable, w, h, ledge, step_ok) -> dict:
    """{tile: the tile before it} of everywhere a walk from `start` gets to (ledge hops included)."""
    came, todo = {start: None}, deque([start])
    while todo:
        cur = todo.popleft()
        for name, dx, dy in _STEPS:
            n = (cur[0] + dx, cur[1] + dy)
            if not (0 <= n[0] < w and 0 <= n[1] < h):
                continue
            if not passable(n):
                n = (cur[0] + 2 * dx, cur[1] + 2 * dy) if ledge(*n) == name else None
                if n is None or not (0 <= n[0] < w and 0 <= n[1] < h) or not passable(n):
                    continue
            elif not step_ok(cur, n):
                continue
            if n not in came:
                came[n] = cur
                todo.append(n)
    return came


def island(starts, land, sea, w: int, h: int, limit: int = 60) -> bool:
    """Do the land tiles next to a target form a small patch (< `limit` tiles) that touches water — an island only Surf reaches? (pure)"""
    if land is None:
        return False
    seen, todo, wet = set(), [p for p in starts if 0 <= p[0] < w and 0 <= p[1] < h and land[p[1]][p[0]]], False
    while todo:
        x, y = todo.pop()
        if (x, y) in seen:
            continue
        seen.add((x, y))
        if len(seen) >= limit:
            return False
        for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if not (0 <= nx < w and 0 <= ny < h):
                continue
            if land[ny][nx]:
                todo.append((nx, ny))
            elif sea[ny][nx]:
                wet = True
    return bool(seen) and wet


class Survey:
    """The current map as seen from the player: ask it `why(tile)` for as many tiles as needed (the floods are kept)."""

    def __init__(self, reader, tilemap, people=()):
        self.reader, self.tm = reader, tilemap
        self.here, self.pos = tuple(reader.read_current_map()), tuple(reader.read_player_pos())
        self.solid = obstacle_tiles(reader)
        known = set().union(*self.solid.values())
        self.people = {tuple(p) for p in people} - known - {self.pos}
        self._floods: dict = {}
        self._grids: dict = {}
        _g, self.w, self.h = self._grid(False)

    def _grid(self, water: bool):
        if water not in self._grids:
            try:
                got = self.tm.passable_grid(surf=water, levels=True)           # raised ground counts, with the game's height rule
                self._step = getattr(self.tm, "level_step_ok", None)
            except TypeError:                                                  # a tilemap without heights
                got, self._step = self.tm.passable_grid(surf=water), None
            self._grids[water] = got
        return self._grids[water]

    def _reach(self, opened: frozenset) -> dict:
        if opened not in self._floods:
            grid, w, h = self._grid("water" in opened)
            shut = set().union(*(t for k, t in self.solid.items() if k not in opened), set() if "people" in opened else self.people)
            free = set().union(*(self.solid[k] for k in opened if k in self.solid))
            side = getattr(self.tm, "side_ok", None)
            level = self._step

            def step_ok(a, b):
                return (side is None or side(a, b)) and (level is None or level(a, b))
            self._floods[opened] = flood(self.pos, lambda t: t not in shut and (bool(grid[t[1]][t[0]]) or t in free), w, h, getattr(self.tm, "ledge_dir", lambda x, y: None), step_ok) \
                if grid is not None else {}
        return self._floods[opened]

    def _ends(self, target: tuple, solid: bool) -> set:
        """Where standing counts as having got there: on the tile, or beside it when it is an object or a wall."""
        grid = self._grid(True)[0]
        x, y = target
        if not solid and grid is not None and 0 <= x < self.w and 0 <= y < self.h and grid[y][x]:
            return {target}
        return {(x + dx, y + dy) for dx, dy in SIDES}

    def _way(self, opened: frozenset, ends: set) -> list | None:
        came = self._reach(opened)
        hit = [e for e in ends if e in came]
        if not hit:
            return None
        ways = []
        for e in hit:
            way = [e]
            while came[way[-1]] is not None:
                way.append(came[way[-1]])
            ways.append(way[::-1])
        return min(ways, key=len)

    def why(self, target, solid: bool = False, tried: bool = True) -> Blocked | None:
        """Why the player cannot walk to `target` (`solid`: an item ball, a person — standing beside it is enough), or None when the way looks open.
        `tried` = the walker has just failed at it, so "it is opened for you" would be a lie."""
        target = tuple(target)
        ends = self._ends(target, solid)
        if self.w == 0 or self._way(frozenset(), ends) is not None:
            return None
        kinds = [k for k in ("boulder", "tree", "rock") if self.solid[k]] + ["water"] + (["people"] if self.people else [])
        for n in range(1, len(kinds) + 1):
            for combo in combinations(kinds, n):
                way = self._way(frozenset(combo), ends)
                if way is not None:
                    return self._explain(combo, way, tried)
        lack = missing(KINDS["water"], self.reader)
        if lack and self._island(ends):                       # a little patch of land ringed by water (Route 12's TM48), whatever else is in the way: only Surf lands there
            return Blocked(f"it is across water — that needs {lack}", True)
        if (pads := self._by_pads(ends)):
            return Blocked(pads, False)
        shut = _puzzle(self.here)
        return Blocked(shut, False, opens=not tried) if shut else Blocked(self._other_side(target), False)

    def _by_pads(self, ends: set) -> str:
        """Saffron Gym: its rooms are joined by teleport pads only, which no walk uses: name the pads that lead to the target ('' elsewhere, or when none do)."""
        grid = self._grid(False)[0]
        if self.here != SAFFRON_GYM or grid is None:
            return ""

        def floor(x, y):
            return 0 <= x < self.w and 0 <= y < self.h and bool(grid[y][x]) and (x, y) not in self.people
        ways = [[tile for kind, tile in acts if kind == "pad"] for e in ends if (acts := plan(self.pos, e, floor, SABRINA_PADS))]
        if not any(ways):
            return ""
        way = min((w for w in ways if w), key=len)
        return ("the rooms here are joined only by teleport pads. From where you stand take the pad" + ("s " if len(way) > 1 else " ")
                + ", then ".join(f"({x},{y})" for x, y in way) + ": walk_to each of them, then your target")

    def _island(self, ends: set) -> bool:
        land, wet = self._grid(False)[0], self._grid(True)[0]
        if land is None or wet is None:
            return False
        sea = [[wet[y][x] and not land[y][x] for x in range(self.w)] for y in range(self.h)]
        return island(ends, land, sea, self.w, self.h)

    def _explain(self, combo: tuple, way: list, tried: bool) -> Blocked:
        parts, lasting = [], False
        for k in combo:
            if k == "people":
                at = next((t for t in way if t in self.people), None)
                if at and at == way[-1]:                                       # not in the way: ON it
                    parts.append(_STANDS_ON.get((self.here, at)) or f"someone or something stands on ({at[0]},{at[1]}) itself, so nobody else can")
                    continue
                parts.append(f"someone or something at ({at[0]},{at[1]}) stands in the only way" if at else "someone stands in the only way")
                continue
            kind = KINDS[k]
            at = next((t for t in way if t in self.solid.get(k, ())), None)
            where = f"a {kind.name} at ({at[0]},{at[1]}) is in the way" if at else "it is across water"
            lack = missing(kind, self.reader)
            if lack:
                lasting = True
                parts.append(f"{where} — that needs {lack}")
            elif not tried:
                parts.append(f"{where} — {kind.does}")
            elif k == "boulder" and _puzzle(self.here):
                parts.append(f"{where} — {_puzzle(self.here)}")
            elif k == "boulder" and "people" in combo:                       # the push was never tried: the person comes first
                parts.append(where)
            elif k == "boulder":
                parts.append(f"{where} and no push from here opens it — leave the map and come back in: the boulders return to their places")
            else:
                parts.append(f"{where} and could not be cleared this time — try use_hm('{kind.move}')")
        return Blocked("; ".join(parts), lasting, opens=not tried and not lasting and "people" not in combo)

    def _other_side(self, target: tuple) -> str:
        """Not joined to us by any ground of this map: say where the way in is, when the map graph knows."""
        try:
            cur = node_for(*self.here, *self.pos)
            tiles = [target, *((target[0] + dx, target[1] + dy) for dx, dy in SIDES)]                  # an item's own tile can be solid and carry no region: ask beside it
            goal = next((n for n in (node_for(*self.here, *t) for t in tiles) if len(n) == 3), cur)
            route = route_to(cur, goal, coarse=False) if goal != cur and len(goal) == 3 else None
            maps = [tuple(s[2][:2]) for s in route or [] if tuple(s[2][:2]) != self.here]
            if maps:
                from knowledge.area_sweeps import AREAS
                area = next((a for a, d in AREAS.items() if self.here in d["maps"]), None)
                return (f"it is in a part of this map that is not joined to where you stand; the way in is from {place_name(maps[-1])}"
                        + (f" (quest('sweep {area}') walks round to it)" if area else ""))
        except Exception:
            log_once("obstacles.other_side", "obstacles: could not route to the other part of the map (ignored)")
        return "no ground on this map joins it to where you stand"


def item_lines(reader, tilemap, balls) -> list[str]:
    """The observation's line(s) about the item balls in view, each blocked one with its reason."""
    if not balls:
        return []
    try:
        survey = Survey(reader, tilemap)
        why = {b: survey.why(b, solid=True, tried=False) for b in balls}
    except Exception:
        log_once("obstacles.items", "obstacles: could not check the way to the items (listing them plainly)")
        why = {}
    out = []
    can = [b for b in balls if not why.get(b) or why[b].opens]
    if can:
        out.append(f"Items on the ground: item ball(s) at {', '.join(f'({x},{y})' for x, y in can)} — call pick_up_items() to collect them before leaving."
                   + "".join(f" ({b[0]},{b[1]}): {why[b].text}." for b in can if why.get(b)))
    out += [f"Out of reach for now: item ball at ({b[0]},{b[1]}) — {why[b].text}." for b in balls if b not in can]
    return out


def obstacle_line(reader) -> str:
    """'Obstacles in view: …' — the boulders, Cut trees and rocks on screen, and what each takes. '' when there are none."""
    parts = []
    for key, gfx in (("boulder", Addr.OBJ_GFX_BOULDER), ("tree", Addr.OBJ_GFX_CUT_TREE), ("rock", Addr.OBJ_GFX_ROCK_SMASH)):
        tiles = sorted(reader.read_objects_by_gfx([gfx]))
        tiles = [t for t in tiles if t[0] >= 0 and t[1] >= 0]
        if tiles:
            kind, lack = KINDS[key], missing(KINDS[key], reader)
            at = ", ".join(f"({x},{y})" for x, y in tiles[:5])
            parts.append(f"{kind.name}{'s' if len(tiles) > 1 else ''} at {at} ({'needs ' + lack if lack else kind.does})")
    return "Obstacles in view: " + "; ".join(parts) + "." if parts else ""
