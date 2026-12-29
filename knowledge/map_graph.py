"""Overworld routing over the generated map graph (knowledge/map_graph_data.py), plus the hand patches the decomp's tiles cannot show.

The connection / warp / kind TABLES are generated (tools/gen_map_graph.py -> map_graph_data.py, regenerable at will). Everything in this file is hand-written and survives a regeneration:
the region-aware routing graph (built from the generated knowledge/map_regions.py), Route 20's two seas, the Cerulean Cave river, Mt. Ember, the Snorlax detours, one hand-added map kind
(the player's house), and the route / nearest-of-kind searches (#472).

Keys are (map_bank, map_id) matching game/constants and MAP_NAMES. Directions are the edge you cross; warp (x, y) are the tile to walk onto (same coordinate space as live
read_warps()/player pos)."""
from knowledge.map_graph_data import MAP_CONNECTIONS, MAP_KIND as _GENERATED_KIND, MAP_WARPS  # noqa: F401  (MAP_CONNECTIONS / MAP_WARPS are this module's public names)

# Multi-floor cave/dungeon maps. A go_to stall here means "still navigating the maze"
# (fight the trainer blocking you, keep pushing to the far-side exit), NOT a gated city
# road — so _register_go_to_stall gives maze guidance instead of the wrong "you need an
# HM / story event" message that made the agent give up and backtrack inside Mt. Moon.
# Bank 1 is the game's "dungeons" map group (Viridian Forest, Mt. Moon, Rock Tunnel, Seafoam,
# Pokémon Tower/Mansion, Silph Co., Victory Road, …) — derived, so new caves need no entry.
DUNGEON_MAPS: frozenset = frozenset(
    m for m in {*MAP_CONNECTIONS, *MAP_WARPS} if m[0] == 1
)

# Map kinds for waypoints: the generated ones (Pokémon Centers, Marts, Gyms) plus one hand-added kind.
MAP_KIND: dict[tuple[int, int], str] = {
    **_GENERATED_KIND,
    (4, 0): "home",         # the player's house in Pallet Town: Mom heals the party for free once the rival is beaten — see HEAL_KINDS
}


# ── Region-aware routing (generated data; see tools/gen_regions.py) ───────────
# Many maps are ONE map id but several DISCONNECTED walkable regions (Route 2/4, every
# cave floor, Silph Co., …). knowledge/map_regions.py is generated from the decomp for ALL
# maps: REGION_GRIDS (tile -> region tag), WARP_ARRIVAL (which region a warp lands in) and
# CONN_LINKS (which regions a seamless edge joins). Split maps become region-qualified
# routing nodes (bank, id, tag); everything else stays a plain (bank, id). No per-map
# hand data: a new cave needs nothing but a regeneration.
#
# Dynamic blockers the tiles can't show (HM obstacles, card-key/switch doors, boulders)
# are not modelled: route_to falls back to the coarse (region-blind) graph when the strict
# region graph finds no route, and the runtime learns failed edges (nav._go_to).
import re  # noqa: E402
from collections import deque  # noqa: E402
from functools import cache  # noqa: E402

from knowledge.map_regions import BLOCKER_LINKS, BLOCKER_PATHS, CONN_LINKS, LEDGE_LINKS, REGION_GRIDS, SURF_LINKS, WARP_ARRIVAL  # noqa: E402

SPLIT_MAPS: frozenset = frozenset(REGION_GRIDS)


# Route 20 is NOT one open sea. Collision tiles seal its east half from its west half (a wall at x=50-51 and blocks at x=80-85 on rows 15-16, read from the decomp's map.bin and
# confirmed by walking into it): the east sea, Route 19's, reaches only the Seafoam island's north shore; the west corridor (the south channel and everything west of x=51, to Cinnabar)
# is reachable only from the sandbar below the island: the way across is the Seafoam cave (island door (60,8) -> 1F -> B1F -> B2F -> B1F -> 1F -> sandbar door (72,14)). The generated
# region grids cover land only, so the two seas are hand data: nodes (3,38,'E') and (3,38,'W') (see _patch_route_20).
ROUTE_20 = (3, 38)
ROUTE_23 = (3, 42)            # region '0' is its north end, past Victory Road; '1' the south road up from Route 22
# Six Island's Green Path: the sea west of x=36 (read from the decomp's map.bin) reaches only the western shore and Outcast Island; the eastern half is behind the Pattern Bush.
GREEN_PATH, OUTCAST_ISLAND, GREEN_PATH_WEST_WATER = (3, 59), (3, 58), 36


def route20_west(x: int, y: int) -> bool:
    """Is sea tile (x, y) on Route 20 in the WEST half (the corridor that leads to Cinnabar)? Else it is the east sea (Route 19's)."""
    return x <= 51 or (y >= 14 and x <= 79)


# Water edges where only some columns lead anywhere: {(map, direction): spans along the edge}. Resort Gorgeous -> Water Labyrinth: the other columns land in sealed pockets of the
# labyrinth's rocks (decomp map.bin: the pocket at its (63..65, 0) has nine tiles and no way on).
SEA_CROSSINGS = {((3, 54), "South"): ((7, 12), (20, 23))}


def region_at(mp: tuple, x: int, y: int) -> str | None:
    """Region tag of tile (x, y) on a split map (a door/warp tile borrows a walkable
    neighbour). None for a plain map or an unwalkable/pocket tile."""
    rows = REGION_GRIDS.get(mp[:2])
    if rows is None:
        return None
    h, w = len(rows), len(rows[0])
    if tuple(mp[:2]) == ROUTE_20:                              # land is region 0 (the island) / 1 (the sandbar); every other tile is sea, in one of two sealed halves
        return rows[y][x] if 0 <= x < w and 0 <= y < h and rows[y][x] != "#" else ("W" if route20_west(x, y) else "E")
    for nx, ny in ((x, y), (x, y + 1), (x, y - 1), (x + 1, y), (x - 1, y)):
        if 0 <= nx < w and 0 <= ny < h and rows[ny][nx] != "#":
            return rows[ny][nx]
    if tuple(mp[:2]) == GREEN_PATH and x <= GREEN_PATH_WEST_WATER:      # open sea on the western side: it lands on the west shore only
        return "1"
    return None


def _all_tags(mp: tuple) -> list:
    return sorted({c for row in REGION_GRIDS[mp] for c in row if c != "#"})


def _with_ledge_ancestors(mp: tuple, tags) -> set:
    """A region can use anything reachable from a region it can ledge-hop DOWN into
    (ledges are one-way), so add every region that reaches one of `tags` via ledges."""
    out = set(tags)
    links = LEDGE_LINKS.get(mp, [])
    changed = bool(links)
    while changed:
        changed = False
        for a, b in links:
            if b in out and a not in out:
                out.add(a)
                changed = True
    return out


def _departure_tags(mp: tuple, x: int, y: int) -> list:
    rows = REGION_GRIDS[mp]
    h, w = len(rows), len(rows[0])
    tags = {rows[ny][nx] for nx, ny in ((x, y), (x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1))
            if 0 <= nx < w and 0 <= ny < h and rows[ny][nx] != "#"}
    return sorted(_with_ledge_ancestors(mp, tags)) if tags else _all_tags(mp)


def node_for(bank: int, id: int, x: int | None = None, y: int | None = None):
    """Live (bank, id[, x, y]) -> routing node. Split maps need x,y to pick the region
    and yield (bank, id, tag); everything else is the plain (bank, id)."""
    if (bank, id) in REGION_GRIDS and x is not None and y is not None:
        tag = region_at((bank, id), x, y)
        if tag is not None:
            return (bank, id, tag)
    return (bank, id)


_SIDES = {"E": "east part", "W": "west part"}


@cache
def _middle_of(mp: tuple, tag: str) -> tuple[int, int] | None:
    """The tile of region `tag` nearest to the region's own centre: a place inside it to point at."""
    tiles = [(x, y) for y, row in enumerate(REGION_GRIDS.get(mp, ())) for x, c in enumerate(row) if c == tag]
    if not tiles:
        return None
    cx, cy = sum(x for x, _ in tiles) / len(tiles), sum(y for _, y in tiles) / len(tiles)
    return min(tiles, key=lambda t: (abs(t[0] - cx) + abs(t[1] - cy), t))


def part_name(mp: tuple, tag=None) -> str:
    """What to call one part of a split map: 'Route 20 (east part)', 'Route 4 (the part around (60,8))'. The region tags are ours and mean nothing to a reader. No tag: the map."""
    from knowledge.places import place_name
    mp = tuple(mp)[:2]
    if tag is None:
        return place_name(mp)
    at = _middle_of(mp, str(tag))
    where = _SIDES.get(str(tag)) or (f"the part around ({at[0]},{at[1]})" if at else "")
    return place_name(mp) + (f" ({where})" if where else "")


def find_part(text: str) -> tuple | None:
    """part_name back to (bank, id, tag); None when `text` does not name a part of a split map."""
    from knowledge.places import find_place
    m = re.fullmatch(r"(.+?) \((?:(east|west) part|the part around \((\d+), ?(\d+)\))\)", str(text).strip(), re.I)
    mp = find_place(m.group(1)) if m else None
    if mp is None or tuple(mp) not in REGION_GRIDS:
        return None
    tag = m.group(2)[0].upper() if m.group(2) else region_at(tuple(mp), int(m.group(3)), int(m.group(4)))
    return (*mp, tag) if tag is not None else None


def _nodes_of(mp: tuple, tag, departing: bool = False):
    if tag is not None:
        if departing:
            return [(mp[0], mp[1], t) for t in sorted(_with_ledge_ancestors(mp, {tag}))]
        return [(mp[0], mp[1], tag)]
    if mp in REGION_GRIDS:                      # split map, region unknown: any region
        return [(mp[0], mp[1], t) for t in _all_tags(mp)]
    return [mp]


def _build_region_graph():
    """node -> [(direction, dest_node)] and node -> [(x, y, dest_node)] (strict graph)."""
    conn: dict = {}
    warp: dict = {}
    for m in set(MAP_CONNECTIONS) | set(MAP_WARPS):
        for direction, dest in MAP_CONNECTIONS.get(m, {}).items():
            if (m, direction, dest) not in CONN_LINKS:      # neither side split: plain edge
                conn.setdefault(m, []).append((direction, dest))
        for (x, y, dest) in MAP_WARPS.get(m, []):
            if m in REGION_GRIDS:
                srcs = [(m[0], m[1], t) for t in _departure_tags(m, x, y)]
            else:
                srcs = [m]
            arr = WARP_ARRIVAL.get((m, (x, y)))
            dns = [(arr[0][0], arr[0][1], arr[1])] if arr else _nodes_of(dest, None)
            for src in srcs:
                for dn in dns:
                    warp.setdefault(src, []).append((x, y, dn))
    for (m, direction, dm), pairs in CONN_LINKS.items():
        for st, dt in pairs:
            for src in _nodes_of(m, st, departing=True):
                for dn in _nodes_of(dm, dt):
                    if (direction, dn) not in conn.setdefault(src, []):
                        conn[src].append((direction, dn))
    return conn, warp


_R_CONN, _R_WARP = _build_region_graph()

# The Cycling Road is a one-way slope: Route 17's pull-down tiles carry you south and the bike cannot climb them (live: from Route 18 north, "Reached the North edge but could not
# cross" at the bottom of Route 17). Celadon -> Fuchsia may take it; Fuchsia -> Celadon goes round by Routes 15-12 (or Saffron).
ONE_WAY_BLOCKED = frozenset({((3, 36), "North", (3, 35)), ((3, 35), "North", (3, 34))})


def _drop_one_way(conn: dict) -> dict:
    return {src: [(d, dest) for d, dest in edges if (tuple(src[:2]), d, tuple(dest[:2])) not in ONE_WAY_BLOCKED] for src, edges in conn.items()}


_R_CONN = _drop_one_way(_R_CONN)


def _patch_route_20() -> None:
    """Split Route 20's sea into its two sealed halves (see ROUTE_20): the east sea (Route 19's) and the west corridor (Cinnabar's) are different nodes with no edge between them.
    The sandbar (region 1: the last trainer, and Seafoam's east door) is washed by the west corridor, so from Cinnabar one surfs right up to it; from the east sea nothing leads there.
    Its cave door is left out of the region graph, and the island (region 0) is linked to neither sea: crossing by the cave means solving Seafoam's boulders / currents, which go_to
    cannot drive (a live attempt walked into B2F with no walkable path to the far warp and ended wandering B3F). Until a crossing driver exists, Fuchsia <-> Cinnabar goes the long way
    round through Pallet and Route 21 (or Fly) — as the watched run ended up doing after three failed tries at Route 20's east end."""
    e, w = (3, 38, "E"), (3, 38, "W")
    _R_CONN.pop(ROUTE_20, None)                                   # the plain node's East / West edges would still join the halves
    _R_CONN[e] = [("East", (3, 37))]
    _R_CONN[w] = [("West", (3, 8))]
    _R_CONN[(3, 37)] = [(d, e if tuple(dest[:2]) == ROUTE_20 else dest) for d, dest in _R_CONN.get((3, 37), [])]
    _R_CONN[(3, 8)] = [(d, w if tuple(dest[:2]) == ROUTE_20 else dest) for d, dest in _R_CONN.get((3, 8), [])]


_patch_route_20()


def _build_blocker_graph():
    """node -> [(x, y, dest node)]: cross a Cut tree / Rock Smash rock from one region of a split map into the next (two-way). (x, y) is the tile on the FAR side:
    walk_to there and it cuts the tree on the way (nav._go_to does the walk). Only used by route_to's second strict pass."""
    blk: dict = {}
    for mp, links in BLOCKER_LINKS.items():
        for ta, tb, ax, ay, bx, by in links:
            na, nb = (mp[0], mp[1], ta), (mp[0], mp[1], tb)
            blk.setdefault(na, []).append((bx, by, nb))
            blk.setdefault(nb, []).append((ax, ay, na))
    for mp, paths in BLOCKER_PATHS.items():                                       # past the tree, on through a part between ledges (Route 9), one way at a time
        for ta, tb, x, y in paths:
            blk.setdefault((mp[0], mp[1], ta), []).append((x, y, (mp[0], mp[1], tb)))
    return blk


_R_BLK = _build_blocker_graph()


def _build_surf_graph():
    """node -> [(x, y, dest node)]: cross a body of water between two land regions of one split map (two-way). (x, y) is a shore tile of the FAR side; walk_to there and it surfs on the way."""
    srf: dict = {}
    for mp, links in SURF_LINKS.items():
        for ta, tb, ax, ay, bx, by in links:
            na, nb = (mp[0], mp[1], ta), (mp[0], mp[1], tb)
            srf.setdefault(na, []).append((bx, by, nb))
            srf.setdefault(nb, []).append((ax, ay, na))
    return srf


_R_SRF = _build_surf_graph()


# Cerulean City's cave door is on a BEACH (x 0-3, y 12-15) that no land touches: x 4-6 is a lake and x 7 a wall (raw map.bin: elevation-1 metatiles). The lake is one body of water with Route 24's river,
# across the seam between the two maps (Route 24's rows 32-39, x 4-8 meet Cerulean's rows 0-4, x 16-20 through the 'up' connection, offset 12). The generated regions model water inside ONE map only,
# so the way in is hand data: surf from Route 24's west bank into its river (a node of its own), cross the seam on the water, and land on the beach (#436).
CERULEAN, ROUTE_24 = (3, 3), (3, 43)
_LAKE_24, _LAKE_CERULEAN = (3, 43, "~"), (3, 3, "~")


# Mt. Ember's exterior: the south arrival (region '2', Kindle Road's door) and the west pocket with the Summit Path door (14,24) (region '1') are joined only by clearing BOTH Strength boulders
# (22,45) and (17,46) — a push puzzle nav._strength_step solves from the live map. The hop's tile is the far (west) side of the boulders (#435).
MT_EMBER_EXTERIOR = (1, 97)


def _patch_mt_ember() -> None:
    _R_BLK.setdefault(MT_EMBER_EXTERIOR + ("2",), []).append((16, 46, MT_EMBER_EXTERIOR + ("1",)))


def _patch_cerulean_lake() -> None:
    _R_SRF.setdefault((3, 43, "0"), []).append((6, 39, _LAKE_24))                # walk_to a river tile at Route 24's south edge from the west bank: it surfs on the way
    _R_CONN[_LAKE_24] = [("South", _LAKE_CERULEAN)]                                  # across the map seam on the water (the same connection the land path uses)
    _R_SRF[_LAKE_CERULEAN] = [(3, 13, (3, 3, "4"))]                                  # onto the beach below the cave door


def _patch_sandbar() -> None:
    """Route 20's sandbar and the west corridor's water, both ways (see _patch_route_20): the last trainer at (73,16) stands there, and a sweep that came from Fuchsia kept failing on him."""
    west, bar = ROUTE_20 + ("W",), ROUTE_20 + ("1",)
    _R_SRF.setdefault(west, []).append((72, 16, bar))
    _R_SRF.setdefault(bar, []).append((72, 17, west))
    _R_WARP.pop(bar, None)                                       # the cave's east door: no way through for go_to
    for node, doors in _R_WARP.items():
        _R_WARP[node] = [d for d in doors if tuple(d[2]) != bar]


_patch_cerulean_lake()
_patch_mt_ember()
_patch_sandbar()
def _patch_outcast_island() -> None:
    """Outcast Island is reached over WATER from Green Path's western shore only (region 1, the side the Pattern Bush's west door comes out on): from the eastern one the way there is through the
    Bush. The region grids cover land, so the strict graph had no edge at all and route_to fell back to a plain 'North', which the eastern shore does not have."""
    west = GREEN_PATH + ("1",)
    _R_CONN.setdefault(west, []).append(("North", OUTCAST_ISLAND))
    _R_CONN[OUTCAST_ISLAND] = [("South", west)]


_patch_outcast_island()


BOND_BRIDGE = (3, 48)


def _patch_bond_bridge() -> None:
    """The east end of Bond Bridge is its own region in the tables, though it walks from the rest; through it lies the only way into Three Island's western corridor (and its hidden item)."""
    west, east = BOND_BRIDGE + ("0",), BOND_BRIDGE + ("1",)
    _R_BLK.setdefault(west, []).append((95, 13, east))
    _R_BLK.setdefault(east, []).append((84, 13, west))


_patch_bond_bridge()

# A sleeping Snorlax is an object, not a tile, so the generated region grids see its square as a wall and split the map in two (Route 12's pier at (14,70): the region
# above it and the one below were joined only by the water beside the pier, i.e. "needs Surf"). Hand data, because it is a fact of the story, not of the tiles:
# {map: [(region above, region below, (x, y) above the Snorlax, (x, y) below it)]}. The crossing is a "snorlax" step that knowledge.gates holds to the map's wake flag.
SNORLAX_LINKS: dict = {(3, 30): [("1", "3", 14, 69, 14, 71)],      # Route 12
                       (3, 34): [("4", "3", 32, 13, 30, 13)]}      # Route 16: Celadon's east end -> the gate house of the Cycling Road


def _build_snorlax_graph():
    """node -> [(x, y, dest node)]: walk past a Snorlax from one region of a split map to the other (two-way). (x, y) is the tile on the FAR side."""
    snz: dict = {}
    for mp, links in SNORLAX_LINKS.items():
        for ta, tb, ax, ay, bx, by in links:
            na, nb = (mp[0], mp[1], ta), (mp[0], mp[1], tb)
            snz.setdefault(na, []).append((bx, by, nb))
            snz.setdefault(nb, []).append((ax, ay, na))
    return snz


_R_SNZ = _build_snorlax_graph()
# Coarse (region-blind) graph — the optimistic fallback.
_C_CONN = _drop_one_way({m: sorted(d.items()) for m, d in MAP_CONNECTIONS.items()})
_C_CONN[(3, 38)] = [(d, dest) for d, dest in _C_CONN.get((3, 38), []) if dest != (3, 8)]       # the sea between Route 20 and Cinnabar is sealed (see ROUTE_20)
_C_CONN[(3, 8)] = [(d, dest) for d, dest in _C_CONN.get((3, 8), []) if dest != (3, 38)]
_C_WARP = MAP_WARPS


def _matches(node, goal) -> bool:
    """A routing node satisfies goal if it's the same node, or (when goal is a
    plain 2-tuple map) any region of that map."""
    return node == goal or (len(goal) == 2 and node[:2] == goal)


# SaffronCity_Connection (3,11) is the dummy "shell" map that lets Routes 5/6/7/8 link up around Saffron on
# paper; on foot it is walled off (the city is entered only through the gatehouses, whose guards want Tea).
# Routing through it sent Cerulean→Vermilion into Saffron's wall ("reached the South edge but could not
# cross") instead of the Underground Path (Route 5 → tunnel → Route 6).
UNWALKABLE_MAPS = frozenset({(3, 11)})


# A lift's door leads back to the floor it stands at, which no table can know (MAP_DYNAMIC), so a trip that began inside one had no way out at all: heal() and go_to() said that nothing was
# reachable. {lift: (its door, a floor to plan from)}: a way out for a trip that STARTS in the lift, never a way through it. The trip is planned again from the floor it comes out on.
LIFT_DOORS = {(1, 46): ((2, 5), (1, 43)),        # Rocket Hideout (agent/skills/hideout.py picks the floor on its panel)
              (1, 58): ((2, 5), (1, 47)),        # Silph Co.
              (2, 11): ((2, 5), (2, 10)),        # Trainer Tower
              (10, 6): ((2, 5), (10, 0))}        # Celadon Department Store


def _search(start, conn, warp, accept, warps=True, avoid_edges=(), avoid_maps=(), blk=None, srf=None):
    """BFS. accept(node) -> truthy ends the search; returns (node, steps) or None.
    avoid_edges: set of (from_node, kind, arg) the runtime has learned are blocked. `blk` (node -> [(x, y, node)]) adds ("cut", (x, y), node) steps:
    walk to the tile beyond a Cut tree / rock (the walk clears it)."""
    q = deque([(start, [])])
    seen = {start}
    while q:
        cur, path = q.popleft()
        cand = [("connection", d, n) for d, n in sorted(conn.get(cur, []), key=str)]
        if warps:
            cand += [("warp", (x, y), n) for (x, y, n) in warp.get(cur, [])]
            cand += [("warp", *LIFT_DOORS[cur[:2]])] if cur == start and cur[:2] in LIFT_DOORS else []
            cand += [("snorlax", (x, y), n) for (x, y, n) in _R_SNZ.get(cur, [])] if conn is _R_CONN else []
            if blk:
                cand += [("cut", (x, y), n) for (x, y, n) in blk.get(cur, [])]
            if srf:
                cand += [("surf", (x, y), n) for (x, y, n) in srf.get(cur, [])]
        for step in cand:
            if (cur, step[0], step[1]) in avoid_edges:
                continue
            nb = step[2]
            if nb in seen or tuple(nb[:2]) in UNWALKABLE_MAPS or tuple(nb[:2]) in avoid_maps:
                continue
            seen.add(nb)
            if accept(nb, step):
                return nb, path + [step]
            q.append((nb, path + [step]))
    return None


def _coarse(node):
    return node[:2]


def bfs_route(start, goal):
    """Connection-only route [(direction, next_map), ...]. [] if already there, None if
    no connection route (gated maps like Route 2 -> Pewter need warps, so None)."""
    steps = route_to(start, goal, warps=False)
    if steps is None:
        return None
    return [(d, m) for kind, d, m in steps]


def _region_starts(start):
    """Region nodes to search from when `start` is a plain map on a regioned one: a tile with no region of its own — open water, the player
    surfing mid-lake. A plain start only reaches the map's plain-keyed edges, which are phantoms there (Route 23's South connection: its bottom row
    is solid wall and the way to Route 22 is a warp from the south shore), so go_to reported 'No walkable opening on the South edge' forever.
    From open water any shore is reachable; each hop is re-routed from wherever the player ends up."""
    if len(start) != 2:
        return []
    mp = tuple(start)
    every = {k for k in (*_R_CONN, *_R_WARP) if len(k) == 3 and k[:2] == mp}
    shores = {n for k, outs in _R_SRF.items() if k[:2] == mp for n in (k, *(o[2] for o in outs)) if n[:2] == mp}
    return sorted(shores or every, key=str)         # the regions the water touches (Surf edges); a map without any: every region


def _shortest(hits):
    hits = [h for h in hits if h is not None]
    return min(hits, key=lambda h: len(h[1])) if hits else None


def route_to(start, goal, warps=True, avoid_edges=(), avoid_maps=(), coarse=True):
    """Shortest route from start to goal over connections (and warps if warps=True).
    Returns a list of steps, [] if already there, or None if unreachable:
      ("connection", direction, next_node)  — cross a seamless edge
      ("warp", (x, y), next_node)           — walk onto a door/stairs tile

    Tries the strict region graph first (a floor split into regions is routed through
    the right ladders); if that finds nothing, falls back to the coarse region-blind graph
    (optimistic about HM/puzzle obstacles the tiles can't show). `avoid_edges` removes
    edges the runtime learned are blocked, as (from_node, kind, arg). `coarse=False` skips the optimistic region-blind fallback.
    """
    if _matches(start, goal):
        return []
    avoid_maps = {tuple(m[:2]) for m in avoid_maps}
    def accept(n, s):
        return _matches(n, goal)

    def strict(st):
        h = _search(st, _R_CONN, _R_WARP, accept, warps, avoid_edges, avoid_maps)
        if h is None and warps:
            # Same strict graph, but a Cut tree / rock may be cleared: a gate the strict view saw as a wall (Route 16's tree before the upper gatehouse) is a real way
            # through — the region-blind fallback below would plan a direct door that skips the gatehouse.
            h = _search(st, _R_CONN, _R_WARP, accept, warps, avoid_edges, avoid_maps, blk=_R_BLK)
        if h is None and warps:
            # …and water: two land regions of one map that touch the same lake / river (Route 10's Power Plant side) are joined by Surf.
            h = _search(st, _R_CONN, _R_WARP, accept, warps, avoid_edges, avoid_maps, blk=_R_BLK, srf=_R_SRF)
        return h
    rstarts = _region_starts(start)
    hit = _shortest([strict(r) for r in rstarts]) if rstarts else None       # a water tile: from any shore, not from the map's phantom plain node
    if hit is None:
        hit = strict(start)
    if hit is None and warps and coarse:
        # coarse fallback: plain maps; a learned-blocked edge is keyed by region node, so
        # also match it by its plain map to keep the avoidance effective.
        coarse_avoid = {(_coarse(f), k, a) for (f, k, a) in avoid_edges}
        c_goal = goal[:2]
        hit = _search(_coarse(start), _C_CONN, {m: [(x, y, n) for (x, y, n) in w]
                                               for m, w in _C_WARP.items()},
                      lambda n, s: n == c_goal, warps, coarse_avoid, avoid_maps)
    return hit[1] if hit else None


HEAL_KINDS = ("pokecenter", "home")        # where the party can be healed: a Pokémon Center, or Mom's house in Pallet Town (free; only once the rival is beaten)


def nearest_of_kind(start, kind, exclude=()):
    """Route to the nearest map of a kind ("pokecenter"/"mart"/"gym"/"home") — or of any of several (a tuple, e.g. HEAL_KINDS).
    Returns (goal_map, steps) or None. Region-aware with a coarse fallback; the returned
    goal_map is the plain (bank, id) of the destination.
    `exclude`: goal maps to skip — ones a trip already failed to reach. The next-nearest is then also searched
    with Cut and Surf (a Center only across water — Route 23's Surf gap to Viridian — is still a Center)."""
    exclude = {tuple(m[:2]) for m in exclude}
    kinds = (kind,) if isinstance(kind, str) else tuple(kind)
    if MAP_KIND.get(start[:2]) in kinds and start[:2] not in exclude:
        return (start[:2], [])

    def ok(n, s):
        return MAP_KIND.get(n[:2]) in kinds and tuple(n[:2]) not in exclude
    rstarts = _region_starts(start)            # a water tile: from any shore of the map, not from its phantom plain node
    hit = _shortest([_search(r, _R_CONN, _R_WARP, ok) for r in rstarts]) if rstarts else None
    if hit is None:
        hit = _search(start, _R_CONN, _R_WARP, ok)
    if hit is None and (exclude or rstarts):
        hit = _shortest([_search(r, _R_CONN, _R_WARP, ok, blk=_R_BLK, srf=_R_SRF) for r in (rstarts or [start])])
    if hit is None:
        hit = _search(start[:2], _C_CONN, _C_WARP, ok)
    return (hit[0][:2], hit[1]) if hit else None


OUTDOOR_BANK = 3               # towns and routes


def way_outside(start):
    """(outdoor map, steps) of the shortest way from `start` (a node_for() node) out of doors — [("warp", (x, y), node), …] — or None. Outdoors already: (map, [])."""
    if start[0] == OUTDOOR_BANK:
        return start[:2], []

    def ok(n, _s):
        return n[0] == OUTDOOR_BANK
    hit = _search(start, _R_CONN, _R_WARP, ok) or _search(start, _R_CONN, _R_WARP, ok, blk=_R_BLK) or _search(start[:2], _C_CONN, _C_WARP, ok)
    return (hit[0][:2], hit[1]) if hit else None


# Maps that carry tall grass — grind relocates to the nearest of these when it's
# invoked somewhere with no reachable grass (e.g. the model called grind() while
# standing in a city). Routes + Viridian Forest; the runtime grass check filters
# any that turn out to be all-water, so this stays a superset, not a hand audit.
# The Pokémon Mansion has no tall grass: every floor tile of its four floors rolls land encounters (Grimer, Koffing, Ponyta, Muk… L26-38), so grind treats those tiles as its grass.
# Victory Road (wild L32-48, every floor tile encounters) is the same: the nearest decent training ground for a team that has cleared the gyms, instead of Cinnabar's Mansion at the other end of the map.
VICTORY_ROAD_MAPS: frozenset = frozenset({(1, 39), (1, 40), (1, 41)})
CAVE_GRIND_MAPS: frozenset = frozenset({(1, 59), (1, 60), (1, 61), (1, 62), *VICTORY_ROAD_MAPS})
GRASS_MAPS: frozenset = frozenset({(1, 0), *((3, i) for i in range(19, 45)), *CAVE_GRIND_MAPS})


def nearest_grass(start, exclude_current: bool = False, avoid=()):
    """Route to the nearest grass-bearing map (a Route or Viridian Forest).
    Returns (goal_map, steps) or None. Region-aware with a coarse fallback. Set
    exclude_current to skip the map you're already on (when you're on grass you
    can't reach and need a fresh entry elsewhere). `avoid` is a set of (bank, id) grass
    maps to skip (e.g. story-gated routes a previous attempt couldn't reach)."""
    avoid = {tuple(a[:2]) for a in avoid}
    if not exclude_current and start[:2] in GRASS_MAPS and start[:2] not in avoid:
        return (start[:2], [])

    def ok(n, s):
        return n[:2] in GRASS_MAPS and n[:2] not in avoid
    hit = _search(start, _R_CONN, _R_WARP, ok)
    if hit is None:
        hit = _search(start[:2], _C_CONN, _C_WARP, ok)
    return (hit[0][:2], hit[1]) if hit else None
