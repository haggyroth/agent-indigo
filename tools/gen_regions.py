#!/usr/bin/env python3
"""Generate knowledge/map_regions.py — walkable-region data for EVERY map — from the decomp.

Usage:
    python tools/gen_regions.py [path-to-pokefirered] > knowledge/map_regions.py

Why: many maps are ONE map id but several DISCONNECTED walkable regions (Mt. Moon's
floors, Route 2/4, Rock Tunnel, Seafoam, Silph Co., Pokémon Tower/Mansion, …). Routing
treated every map as a single node, so each new cave needed a hand-made fix. This derives
the regions mechanically, so any map is handled by the same router:

  * passability  = exactly what game/tilemap_reader.passable_grid() uses: a block is
                   walkable iff elevation nibble == 3 AND collision bits == 0 (map.bin u16:
                   id | collision<<10 | elev<<12)
  * regions      = 4-connected components of the walkable tiles
  * "interesting"= a region that touches a warp or a seamless-connection edge. A map with
                   >= 2 interesting regions is "split"; its routing nodes are (bank, id, tag).
  * arrival tags = which region you land in via each warp / seamless connection, from the
                   decomp's dest_warp_id pairing and the connection offsets.

Dynamic blockers the tilemap can't show (HM obstacles, card-key doors, switch doors, boulders)
are NOT modelled here; the runtime handles those (see nav._go_to blocked-edge learning).
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from game.tilemap_reader import BLOCKED_SIDES, bridge_tiles, deck_step_ok, side_step_ok   # noqa: E402  (the same rules the live walker uses)

ELEV_FLOOR = 3
DIRW = {"up": "North", "down": "South", "left": "West", "right": "East"}
ALPHA = "0123456789abcdefghijklmnopqrstuvwxyz"


def load(pf):
    groups = json.load(open(f"{pf}/data/maps/map_groups.json"))
    layouts = {l["id"]: l for l in json.load(open(f"{pf}/data/layouts/layouts.json"))["layouts"] if "id" in l}
    maps, const_to_gn = {}, {}
    for gi, gname in enumerate(groups["group_order"]):
        if not gname.startswith("gMapGroup_"):
            continue
        for ni, dname in enumerate(groups[gname]):
            mj = f"{pf}/data/maps/{dname}/map.json"
            if os.path.exists(mj):
                d = json.load(open(mj))
                const_to_gn[d["id"]] = (gi, ni)
                maps[(gi, ni)] = d
    return maps, const_to_gn, layouts


def tileset_attrs(pf):
    """gTileset_X -> list of u32 metatile attributes (behavior = attr & 0x1FF)."""
    hdr = open(f"{pf}/src/data/tilesets/headers.h").read()
    inc = open(f"{pf}/src/data/tilesets/metatiles.h").read()
    path = dict(re.findall(r'const u32 (gMetatileAttributes_\w+)\[\] = INCBIN_U32\("([^"]+)"\)', inc))
    out = {}
    for name, body in re.findall(r"const struct Tileset (gTileset_\w+)\s*=\s*\{(.*?)\};", hdr, re.S):
        m = re.search(r"\.metatileAttributes\s*=\s*(\w+)", body)
        if m and m.group(1) in path:
            raw = open(f"{pf}/{path[m.group(1)]}", "rb").read()
            out[name] = [int.from_bytes(raw[i:i + 4], "little") for i in range(0, len(raw) - 3, 4)]
    return out


LEDGE = {0x38: (1, 0), 0x39: (-1, 0), 0x3A: (0, -1), 0x3B: (0, 1)}   # MB_JUMP_E/W/N/S
NUM_PRIMARY = 640
# Objects that physically block a tile until the right HM/event (Cut tree, Rock Smash rock,
# Strength boulder, sleeping Snorlax). The tilemap shows them as plain floor, so without this
# a Cut-tree-sealed gate looked reachable (Route 2's east building). Treated as walls here;
# route_to retries with BLOCKER_LINKS (the Cut trees / Rock Smash rocks, below) before it falls
# back to the optimistic graph — that fallback is region-blind and plans through the gatehouse-less
# direct door (Route 16's Fly house).
BLOCKER_GFX = ("CUT_TREE", "ROCK_SMASH_ROCK", "PUSHABLE_BOULDER", "SNORLAX")
SOFT_BLOCKER_GFX = ("CUT_TREE", "ROCK_SMASH_ROCK")      # an HM clears these: a link between the regions they separate


def behaviours(pf, layout, attrs):
    """[(x, y, MB_*)] for every tile of the layout whose tileset attributes are known."""
    prim, sec = attrs.get(layout["primary_tileset"]), attrs.get(layout["secondary_tileset"])
    w, h = layout["width"], layout["height"]
    raw = open(f"{pf}/{layout['blockdata_filepath']}", "rb").read()
    out = []
    for y in range(h):
        for x in range(w):
            i = (y * w + x) * 2
            if i + 1 >= len(raw):
                continue
            mid = (raw[i] | (raw[i + 1] << 8)) & 0x3FF
            arr, idx = (prim, mid) if mid < NUM_PRIMARY else (sec, mid - NUM_PRIMARY)
            if arr is None or idx >= len(arr):
                continue
            out.append((x, y, arr[idx] & 0x1FF))
    return out


def ledge_tiles(pf, layout, attrs):
    """[(x, y, dx, dy)] of one-way ledge tiles on the layout."""
    return [(x, y) + LEDGE[beh] for x, y, beh in behaviours(pf, layout, attrs) if beh in LEDGE]


def grid_for(pf, layout):
    w, h = layout["width"], layout["height"]
    raw = open(f"{pf}/{layout['blockdata_filepath']}", "rb").read()
    g = [[False] * w for _ in range(h)]
    for y in range(h):
        for x in range(w):
            i = (y * w + x) * 2
            if i + 1 < len(raw):
                v = raw[i] | (raw[i + 1] << 8)
                g[y][x] = ((v >> 12) & 0xF) == ELEV_FLOOR and ((v >> 10) & 0x3) == 0   # collision==0
    decks, ramps = bridge_tiles(lambda x, y: raw[(y * w + x) * 2] | (raw[(y * w + x) * 2 + 1] << 8) if (y * w + x) * 2 + 1 < len(raw) else 0xFFFF,
                                w, h)
    for x, y in decks | ramps:
        g[y][x] = True
    return g, w, h, decks, ramps


def water_grid(pf, layout):
    """[[bool]] water tiles (elevation nibble 1, no collision): what Surf can cross."""
    w, h = layout["width"], layout["height"]
    raw = open(f"{pf}/{layout['blockdata_filepath']}", "rb").read()
    wg = [[False] * w for _ in range(h)]
    for y in range(h):
        for x in range(w):
            i = (y * w + x) * 2
            if i + 1 < len(raw):
                v = raw[i] | (raw[i + 1] << 8)
                wg[y][x] = ((v >> 12) & 0xF) == 1 and ((v >> 10) & 0x3) == 0
    return wg


def surf_links(lab, wg, w, h):
    """{(label a, label b, a shore tile, b shore tile)}: two land regions that touch the SAME connected body of water (Surf crosses between them)."""
    seen = [[False] * w for _ in range(h)]
    out = set()
    for y0 in range(h):
        for x0 in range(w):
            if not wg[y0][x0] or seen[y0][x0]:
                continue
            stack, shore = [(x0, y0)], {}
            seen[y0][x0] = True
            while stack:
                cx, cy = stack.pop()
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    nx, ny = cx + dx, cy + dy
                    if not (0 <= nx < w and 0 <= ny < h):
                        continue
                    if wg[ny][nx]:
                        if not seen[ny][nx]:
                            seen[ny][nx] = True
                            stack.append((nx, ny))
                    elif lab[ny][nx] >= 0:
                        shore.setdefault(lab[ny][nx], (nx, ny))          # the first shore tile found per land region
            labels = sorted(shore)
            for i, a in enumerate(labels):
                for b in labels[i + 1:]:
                    out.add((a, b) + shore[a] + shore[b])
    return out


def components(g, w, h, decks=frozenset(), ramps=frozenset(), sides=None):
    deck, side = deck_step_ok(decks, ramps), side_step_ok(lambda t: (sides or {}).get(t, ""))

    def ok(a, b):
        return deck(a, b) and side(a, b)
    lab = [[-1] * w for _ in range(h)]
    n = 0
    for y in range(h):
        for x in range(w):
            if g[y][x] and lab[y][x] < 0:
                stack = [(x, y)]
                lab[y][x] = n
                while stack:
                    cx, cy = stack.pop()
                    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                        nx, ny = cx + dx, cy + dy
                        if 0 <= nx < w and 0 <= ny < h and g[ny][nx] and lab[ny][nx] < 0 and ok((cx, cy), (nx, ny)):
                            lab[ny][nx] = n
                            stack.append((nx, ny))
                n += 1
    return lab, n


def pocket_tags(lab, w, h, soft, tags):
    """{component label: tag} for pockets (no warp or edge of their own) that sit behind Cut trees / Rock Smash rocks: you only get into one by clearing the obstacle, so
    it belongs to the region on the other side. Unlabelled, routing from inside one took every ladder of the floor to be in reach (Cerulean Cave 2F, behind the rock at (9,13)).
    A pocket between two different regions stays unlabelled: which one is open depends on the rock that was smashed."""
    near = {}
    soft = set(soft)
    for ox, oy in soft:                      # rocks side by side open into each other
        group, stack = {(ox, oy)}, [(ox, oy)]
        labels = set()
        while stack:
            cx, cy = stack.pop()
            for nx, ny in ((cx + 1, cy), (cx - 1, cy), (cx, cy + 1), (cx, cy - 1)):
                if (nx, ny) in soft:
                    if (nx, ny) not in group:
                        group.add((nx, ny))
                        stack.append((nx, ny))
                elif 0 <= nx < w and 0 <= ny < h and lab[ny][nx] >= 0:
                    labels.add(lab[ny][nx])
        for a in labels:
            near.setdefault(a, set()).update(labels - {a})
    out = {}
    for pocket in (lbl for lbl in near if lbl not in tags):
        seen, stack, found = {pocket}, [pocket], set()
        while stack:                         # through further pockets, stopping at the first labelled region
            for b in near.get(stack.pop(), ()):
                if b in tags:
                    found.add(tags[b])
                elif b not in seen:
                    seen.add(b)
                    stack.append(b)
        if len(found) == 1:
            out[pocket] = found.pop()
    return out


def pocket_paths(blk, ledges, tags):
    """(ledge paths, tree paths) between two TAGGED regions that run through pockets with no tag of their own — [(from, to)] and [(from, to, x, y)], one-way, labels; (x, y) is the tile the
    last hop lands on. Only regions that touch were linked, so Route 9 (its Cut tree opens into a middle part between ledges, with no door or edge) was two halves with no way between them,
    and every trip from Lavender back to Cerulean was held to need Saffron and the Tea. `blk` / `ledges`: gen_regions' {(a, b, ax, ay, bx, by)} trees and {(a, b, bx, by)} ledge hops."""
    hops = {}
    for a, b, ax, ay, bx, by in blk:
        hops.setdefault(a, []).append((b, True, bx, by))
        hops.setdefault(b, []).append((a, True, ax, ay))
    for a, b, bx, by in ledges:
        hops.setdefault(a, []).append((b, False, bx, by))
    by_ledge, by_tree = set(), {}
    for start in sorted(tags):
        seen, todo = {(start, False)}, [(start, False)]
        while todo:                                                         # breadth first; a state is (region, was a tree on the way?)
            here, cut = todo.pop(0)
            for there, tree, x, y in sorted(hops.get(here, [])):
                state = (there, cut or tree)
                if there in tags:
                    if here != start and there != start:                    # a direct hop is in LEDGE_LINKS / BLOCKER_LINKS already
                        if state[1]:
                            by_tree.setdefault((start, there), (x, y))
                        else:
                            by_ledge.add((start, there))
                elif state not in seen:
                    seen.add(state)
                    todo.append(state)
    direct = {(a, b) for a, b, *_ in ledges} | by_ledge
    crossed = {(a, b) for a, b, *_ in blk} | {(b, a) for a, b, *_ in blk}
    return sorted(by_ledge), sorted((a, b, x, y) for (a, b), (x, y) in by_tree.items() if (a, b) not in direct | crossed)


def arrival_label(lab, w, h, x, y):
    """Region you stand in after a warp lands on (x, y): the tile itself if walkable, else
    the tile the game walks you out onto (prefer south/the doormat exit)."""
    for nx, ny in ((x, y), (x, y + 1), (x, y - 1), (x + 1, y), (x - 1, y)):
        if 0 <= nx < w and 0 <= ny < h and lab[ny][nx] >= 0:
            return lab[ny][nx]
    return None


def departure_labels(lab, w, h, x, y):
    """Regions from which you can step onto warp tile (x, y)."""
    out = set()
    for nx, ny in ((x, y), (x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
        if 0 <= nx < w and 0 <= ny < h and lab[ny][nx] >= 0:
            out.add(lab[ny][nx])
    return out


def main():
    pf = os.path.expanduser(sys.argv[1] if len(sys.argv) > 1 else "~/Projects/pokefirered")
    maps, c2g, layouts = load(pf)
    attrs = tileset_attrs(pf)
    info = {}   # gn -> dict(lab, w, h, interesting set, remap)
    for gn, d in maps.items():
        lay = layouts.get(d.get("layout"))
        if not lay:
            continue
        g, w, h, decks, ramps = grid_for(pf, lay)
        soft = []
        for o in d.get("object_events") or []:
            if any(k in o.get("graphics_id", "") for k in BLOCKER_GFX):
                ox, oy = int(o["x"]), int(o["y"])
                if 0 <= ox < w and 0 <= oy < h:
                    if any(k in o.get("graphics_id", "") for k in SOFT_BLOCKER_GFX) and g[oy][ox]:
                        soft.append((ox, oy))
                    g[oy][ox] = False
        sides = {(x, y): BLOCKED_SIDES[beh] for x, y, beh in behaviours(pf, lay, attrs) if beh in BLOCKED_SIDES}
        lab, n = components(g, w, h, decks, ramps, sides)
        blk = set()                              # (label a, label b, a-side tile, b-side tile): a tree between two regions, straight through
        for (ox, oy) in soft:
            for (ax, ay), (bx, by) in (((ox - 1, oy), (ox + 1, oy)), ((ox, oy - 1), (ox, oy + 1))):
                if 0 <= ax < w and 0 <= ay < h and 0 <= bx < w and 0 <= by < h and lab[ay][ax] >= 0 and lab[by][bx] >= 0 and lab[ay][ax] != lab[by][bx]:
                    blk.add((lab[ay][ax], lab[by][bx], ax, ay, bx, by))
        touch = set()
        for wv in d.get("warp_events") or []:
            touch |= departure_labels(lab, w, h, int(wv["x"]), int(wv["y"]))
            a = arrival_label(lab, w, h, int(wv["x"]), int(wv["y"]))
            if a is not None:
                touch.add(a)
        for c in d.get("connections") or []:
            if c["direction"] not in DIRW:
                continue
            edge = {"up": [(x, 0) for x in range(w)], "down": [(x, h - 1) for x in range(w)],
                    "left": [(0, y) for y in range(h)], "right": [(w - 1, y) for y in range(h)]}[c["direction"]]
            for (x, y) in edge:
                if lab[y][x] >= 0:
                    touch.add(lab[y][x])
        ledges = set()
        for (lx, ly, dx, dy) in ledge_tiles(pf, lay, attrs):
            ax, ay, bx, by = lx - dx, ly - dy, lx + dx, ly + dy
            if 0 <= ax < w and 0 <= ay < h and 0 <= bx < w and 0 <= by < h:
                la, lb = lab[ay][ax], lab[by][bx]
                if la >= 0 and lb >= 0 and la != lb:
                    ledges.add((la, lb, bx, by))          # one-way: hop from region la down to lb, landing on (bx, by)
        info[gn] = dict(lab=lab, w=w, h=h, touch=touch, ledges=ledges, blk=blk, soft=soft, surf=surf_links(lab, water_grid(pf, lay), w, h))
    # Incoming connections also make a region interesting on the DESTINATION side.
    for gn, d in maps.items():
        for c in d.get("connections") or []:
            dst = c2g.get(c["map"])
            if dst in info and c["direction"] in DIRW:
                _mark_incoming(info, gn, d, c, dst)
    split = {gn: sorted(v["touch"]) for gn, v in info.items() if len(v["touch"]) >= 2}
    tag = {gn: {lbl: ALPHA[i] for i, lbl in enumerate(lbls)} for gn, lbls in split.items()}

    def node_tag(gn, lbl):
        return tag[gn].get(lbl) if gn in split else None

    paths = {gn: pocket_paths(info[gn]["blk"], info[gn]["ledges"], tag[gn]) for gn in split}
    pockets = {gn: pocket_tags(info[gn]["lab"], info[gn]["w"], info[gn]["h"], info[gn]["soft"], tag[gn]) for gn in split}

    out = sys.stdout
    out.write('"""Walkable-region data for every split map. GENERATED by tools/gen_regions.py —\n')
    out.write('do not edit. See that file for the model. Keys are (map_bank, map_id)."""\n\n')
    out.write("# Maps with >= 2 disconnected walkable regions that touch a warp/connection.\n")
    out.write("# Rows: '#' = not walkable (or an unreachable pocket), else the region tag char. A pocket behind a Cut tree / rock carries the region it opens into.\n")
    out.write("REGION_GRIDS: dict[tuple[int, int], list[str]] = {\n")
    for gn in sorted(split):
        v = info[gn]
        out.write(f"    {gn}: [\n")
        for y in range(v["h"]):
            row = "".join(tag[gn].get(v["lab"][y][x]) or pockets[gn].get(v["lab"][y][x], "#") for x in range(v["w"]))
            out.write(f'        "{row}",\n')
        out.write("    ],\n")
    out.write("}\n\n")

    # warp arrival tags (only needed when the DEST map is split)
    out.write("# (src map, (warp x, y)) -> (dest map, region tag you land in)  [dest maps that are split]\n")
    out.write("WARP_ARRIVAL: dict[tuple, tuple[tuple[int, int], str]] = {\n")
    for gn in sorted(maps):
        d = maps[gn]
        for wv in d.get("warp_events") or []:
            dst = c2g.get(wv["dest_map"])
            if dst not in split:
                continue
            did = int(wv["dest_warp_id"])
            dwarps = maps[dst].get("warp_events") or []
            if did >= len(dwarps):
                continue
            dx, dy = int(dwarps[did]["x"]), int(dwarps[did]["y"])
            v = info[dst]
            a = arrival_label(v["lab"], v["w"], v["h"], dx, dy)
            t = node_tag(dst, a)
            if t:
                out.write(f"    ({gn}, ({int(wv['x'])}, {int(wv['y'])})): ({dst}, \"{t}\"),\n")
    out.write("}\n\n")

    # seamless connections: (src map, direction) -> [(src tag|None, dest map, dest tag|None)]
    out.write("# (src map, direction, dest map) -> [(src region tag or None, dest region tag or None)]\n")
    out.write("CONN_LINKS: dict[tuple, list[tuple]] = {\n")
    for gn in sorted(maps):
        d = maps[gn]
        if gn not in info:
            continue
        for c in d.get("connections") or []:
            dst = c2g.get(c["map"])
            dr = DIRW.get(c["direction"])
            if dst not in info or not dr:
                continue
            links = set()
            vs, vd = info[gn], info[dst]
            for (x, y, tx, ty) in _edge_pairs(c["direction"], int(c["offset"]), vs["w"], vs["h"], vd["w"], vd["h"]):
                ls, ld = vs["lab"][y][x], vd["lab"][ty][tx]
                if ls < 0 or ld < 0:
                    continue
                links.add((node_tag(gn, ls), node_tag(dst, ld)))
            if links and (gn in split or dst in split):
                out.write(f"    ({gn}, \"{dr}\", {dst}): [{', '.join(f'({a!r}, {b!r})' for a, b in sorted(links, key=str))}],\n")
    out.write("}\n\n")
    # Valid edge span per seamless connection: only src edge tiles whose neighbour exists in the dest map
    # actually cross (Route 21 is wider than Cinnabar). nav._go_to_map restricts its target tiles to this.
    out.write("\n# (src map, direction, dest map) -> (lo, hi): src edge coordinate (x for North/South, y for\n")
    out.write("# East/West) range that connects to the dest map.\n")
    out.write("CONN_RANGES: dict[tuple, tuple[int, int]] = {\n")
    for gn in sorted(maps):
        d = maps[gn]
        if gn not in info:
            continue
        for c in d.get("connections") or []:
            dst = c2g.get(c["map"])
            dr = DIRW.get(c["direction"])
            if dst not in info or not dr:
                continue
            vs, vd = info[gn], info[dst]
            coords = []
            for (x, y, tx, ty) in _edge_pairs(c["direction"], int(c["offset"]), vs["w"], vs["h"], vd["w"], vd["h"]):
                coords.append(x if c["direction"] in ("up", "down") else y)
            if coords:
                out.write(f"    ({gn}, \"{dr}\", {dst}): ({min(coords)}, {max(coords)}),\n")
    out.write("}\n\n")
    out.write("# One-way ledge hops between regions of the same map: (from tag, to tag). A region can\n")
    out.write("# use any warp/edge reachable from a region it can ledge-hop into.\n")
    out.write("LEDGE_LINKS: dict[tuple[int, int], list[tuple[str, str]]] = {\n")
    for gn in sorted(split):
        links = sorted({(tag[gn][a], tag[gn][b]) for (a, b, *_at) in info[gn]["ledges"] if a in tag[gn] and b in tag[gn]}
                       | {(tag[gn][a], tag[gn][b]) for a, b in paths[gn][0]})
        if links:
            out.write(f"    {gn}: {links!r},\n")
    out.write("}\n\n")
    out.write("# Cut trees / Rock Smash rocks between two regions of the same map: (tag a, tag b, a-side tile x, y, b-side tile x, y). Two-way; usable only\n")
    out.write("# with the HM, so route_to tries it only after the strict search without it found nothing.\n")
    out.write("BLOCKER_LINKS: dict[tuple[int, int], list[tuple]] = {\n")
    for gn in sorted(split):
        links = sorted({(tag[gn][a], tag[gn][b], ax, ay, bx, by) for (a, b, ax, ay, bx, by) in info[gn]["blk"]
                        if a in tag[gn] and b in tag[gn]})
        if links:
            out.write(f"    {gn}: {links!r},\n")
    out.write("}\n\n")
    out.write("# The same, where the way past the tree runs on through a part with no door or edge of its own (and over ledges): (from tag, to tag, x, y of the tile it comes out on).\n")
    out.write("# ONE-WAY each, because of the ledges.\n")
    out.write("BLOCKER_PATHS: dict[tuple[int, int], list[tuple]] = {\n")
    for gn in sorted(split):
        if paths[gn][1]:
            out.write(f"    {gn}: {[(tag[gn][a], tag[gn][b], x, y) for a, b, x, y in paths[gn][1]]!r},\n")
    out.write("}\n\n")
    out.write("# Land regions of one map that touch the same body of water: (tag a, tag b, a-shore x, y, b-shore x, y). Two-way; Surf crosses. route_to's third pass.\n")
    out.write("SURF_LINKS: dict[tuple[int, int], list[tuple]] = {\n")
    for gn in sorted(split):
        links = sorted({(tag[gn][a], tag[gn][b], ax, ay, bx, by) for (a, b, ax, ay, bx, by) in info[gn]["surf"]
                        if a in tag[gn] and b in tag[gn]})
        if links:
            out.write(f"    {gn}: {links!r},\n")
    out.write("}\n")


def _edge_pairs(direction, off, ws, hs, wd, hd):
    """Yield (src_x, src_y, dest_x, dest_y) for every src edge tile that has a dest tile."""
    if direction == "right":
        for y in range(hs):
            ty = y - off
            if 0 <= ty < hd:
                yield (ws - 1, y, 0, ty)
    elif direction == "left":
        for y in range(hs):
            ty = y - off
            if 0 <= ty < hd:
                yield (0, y, wd - 1, ty)
    elif direction == "down":
        for x in range(ws):
            tx = x - off
            if 0 <= tx < wd:
                yield (x, hs - 1, tx, 0)
    elif direction == "up":
        for x in range(ws):
            tx = x - off
            if 0 <= tx < wd:
                yield (x, 0, tx, hd - 1)


def _mark_incoming(info, gn, d, c, dst):
    vs, vd = info[gn], info[dst]
    for (x, y, tx, ty) in _edge_pairs(c["direction"], int(c["offset"]), vs["w"], vs["h"], vd["w"], vd["h"]):
        if vd["lab"][ty][tx] >= 0:
            vd["touch"].add(vd["lab"][ty][tx])


if __name__ == "__main__":
    main()
