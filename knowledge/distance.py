"""How far apart two places are, in walking tiles (pure; estimates from the map sizes, not a path search).

The map graph counts hops, and a hop is anything from a 10-tile doorway to Route 12's 120-tile pier. Grind-site choice needs the real cost of
walking: a watched run trained on Route 13, two routes from the nearest Pokémon Center, and spent a few hundred tiles to heal every time."""
from functools import lru_cache

from knowledge.map_dims import MAP_DIMS
from knowledge.map_graph import MAP_KIND, route_to
from knowledge.map_regions import REGION_GRIDS

DEFAULT_DIM = (30, 30)
WARP_TILES = 14          # walking to a door / stairs and through the room beyond it
OBSTACLE_TILES = 8       # a Cut tree, a Snorlax, a stretch of water inside a map
ARRIVAL_SHARE = 0.3      # the last map: how far in from its edge the thing we want is, as a share of its length along the way in


@lru_cache(maxsize=None)
def _region_dims(node: tuple) -> tuple[int, int] | None:
    """(width, height) of one walkable part of a split map, or None."""
    tiles = [(x, y) for y, row in enumerate(REGION_GRIDS.get(node[:2], ())) for x, c in enumerate(row) if c == node[2]]
    if not tiles:
        return None
    xs, ys = [x for x, _ in tiles], [y for _, y in tiles]
    return max(xs) - min(xs) + 1, max(ys) - min(ys) + 1


def _span(node, direction: str, part_only: bool = False) -> int:
    """The length of `node` along `direction`; with `part_only`, of the PART it names (Route 23's north half is 33 tiles of the map's 160)."""
    part = _region_dims(tuple(node)) if part_only and len(node) > 2 else None
    w, h = part or MAP_DIMS.get(tuple(node[:2]), DEFAULT_DIM)
    return h if direction in ("North", "South") else w


def route_tiles(route, start_map=None) -> float:
    """Estimated walking tiles along `route` (route_to's steps) from `start_map` (a map, or a routing node with the part of a split map): a seamless crossing walks the map being left end to
    end (half of it for the first map, where the player already is somewhere inside), a warp costs a flat WARP_TILES. A part of a split map that the trip starts in or enters by a door,
    and leaves by an edge, counts as its own length: the rest of the map is not on the way. (One reached over an obstacle inside the map keeps the whole length: its other parts were.)"""
    if not route:
        return 0.0
    total, cur, by_door = 0.0, tuple(start_map) if start_map else None, True
    for i, (kind, arg, dest) in enumerate(route):
        if kind == "connection":
            length = _span(cur if cur else dest, arg, part_only=by_door)
            total += length * 0.5 if i == 0 else length
        elif kind == "warp":
            total += WARP_TILES
        else:
            total += OBSTACLE_TILES
        cur, by_door = tuple(dest), kind == "warp"
    kind, arg, dest = route[-1]
    return total + ARRIVAL_SHARE * _span(dest, arg if kind == "connection" else "East")


def tiles_between(start, goal) -> float | None:
    """Estimated walking tiles from routing node `start` to map `goal`, or None when the graph has no route."""
    route = route_to(start, goal)
    return None if route is None else route_tiles(route, start)


PLATEAU_CENTER = (13, 0)


@lru_cache(maxsize=None)
def pokecenter_tiles(site: tuple) -> float | None:
    """Tiles from the nearest Pokémon Center to `site` (a map): what every heal trip costs one way."""
    best = None
    for pc, kind in MAP_KIND.items():
        if pc == PLATEAU_CENTER:
            continue            # past Victory Road's puzzles: counting it made the cave's floors look 63-104 tiles from a Center when the walk to Viridian's is 126+
        if kind in ("pokecenter", "home"):          # Mom's house heals too (once the rival is beaten — always true by the time anyone grinds far from Pallet)
            d = tiles_between(pc, tuple(site[:2]))
            if d is not None and (best is None or d < best):
                best = d
    return best
