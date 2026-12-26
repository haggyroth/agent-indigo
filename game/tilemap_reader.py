"""
game/tilemap_reader.py — ROM map tile passability reader.

Reads the u16 map[] array from gMapHeader.mapLayout (ROM).
Passability is encoded in bits 12-15 (elevation field) of each tile entry:

  elevation 3 (0x3xxx) — normal walkable floor
  elevation 1 (0x1xxx) — water (needs Surf; behavior byte typically 0x13–0x16)
  elevation 0 (0x0xxx) — impassable: trees, building walls, fences
  elevation 2 (0x2xxx) — not observed yet; treated as impassable by default

Empirically verified via diagnostic_tilemap.py on FRLG US (AGB-BPGE):
  - Viridian City floor tiles:    0x316F, 0x316E → elev=3 ✓ passable
  - Viridian City tree:           0x0016        → elev=0 ✗ wall
  - Pokemon Center building wall: 0x04BA        → elev=0 ✗ wall
  - Pallet Town floor:            0x3009        → elev=3 ✓ passable
  - Pallet Town water:            0x112A        → elev=1 ✗ water (no Surf)
"""
import logging
from dataclasses import dataclass

from typing import TYPE_CHECKING
from game.constants import Addr

logger = logging.getLogger(__name__)

ELEV_WALL  = 0
ELEV_WATER = 1
ELEV_FLOOR = 3
ELEV_ANY = 15        # joins any height
ELEV_BRIDGE = 4      # a bridge deck (Safari Zone East…): walkable, but only when a ramp joins it to ordinary floor


if TYPE_CHECKING:
    from game.mgba_core import NativeMGBAClient


def bridge_tiles(entry, w: int, h: int) -> tuple[set, set]:
    """(decks, ramps): the walkable bridge-deck tiles and the ramp tiles that lead onto them, given `entry(x, y)` -> the map's
    u16 block entry.

    A deck is elevation 4 / collision 0, entered through RAMP tiles (elevation 0 / collision 0) that touch it; the player steps
    floor -> ramp -> deck because elevation 0 matches any level. A deck counts only when one of its ramps also touches ordinary
    floor (elevation 3 / collision 0) — a raised platform with no ramp stays a wall, so this cannot invent a shortcut. Stepping
    straight from floor onto a deck (or back) is NOT allowed: see `deck_step_ok`."""
    def kind(x, y):
        v = entry(x, y)
        elev, coll = (v >> 12) & 0xF, (v >> 10) & 0x3
        if coll:
            return None
        return "floor" if elev == ELEV_FLOOR else "deck" if elev == ELEV_BRIDGE else "ramp" if elev == 0 else None

    def around(x, y):
        return [(nx, ny) for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)) if 0 <= nx < w and 0 <= ny < h]

    kinds = {(x, y): kind(x, y) for y in range(h) for x in range(w)}
    ramps = {p for p, k in kinds.items() if k == "ramp" and any(kinds[q] == "deck" for q in around(*p))}
    todo = [p for p in ramps if any(kinds[q] == "floor" for q in around(*p))]
    seen = set()
    while todo:                                   # flood the deck (and further ramps) from the ramps that touch floor
        p = todo.pop()
        if p in seen:
            continue
        seen.add(p)
        for q in around(*p):
            if q not in seen and (kinds[q] == "deck" or (kinds[q] == "ramp" and q in ramps)):
                todo.append(q)
    return {p for p in seen if kinds[p] == "deck"}, {p for p in seen if kinds[p] == "ramp"}


def deck_step_ok(decks: set, ramps: set):
    """edge_ok(a, b) for the path finder: no direct step between a bridge deck and ordinary floor (ramps join them)."""
    def ok(a, b):
        return (a in decks) == (b in decks) or a in ramps or b in ramps
    return ok


# One-sided edges (MB_IMPASSABLE_EAST … SOUTHWEST): a floor tile one side of which cannot be crossed — the foot of a cliff in Mt. Moon or Mt. Ember.
BLOCKED_SIDES = {0x30: "E", 0x31: "W", 0x32: "N", 0x33: "S", 0x34: "NE", 0x35: "NW", 0x36: "SE", 0x37: "SW"}
_SIDE_OF_STEP = {(1, 0): ("E", "W"), (-1, 0): ("W", "E"), (0, -1): ("N", "S"), (0, 1): ("S", "N")}     # step -> (side left by, side entered by)


def side_step_ok(sides_at):
    """edge_ok(a, b) for one-sided edges, given `sides_at((x, y))` -> that tile's blocked sides ("" for none). The game's own rule (IsMetatileDirectionallyImpassable): not out
    through a blocked side of `a`, not in through a blocked side of `b`. True for anything that is not a single step (a ledge hop)."""
    def ok(a, b):
        sides = _SIDE_OF_STEP.get((b[0] - a[0], b[1] - a[1]))
        return sides is None or (sides[0] not in sides_at(a) and sides[1] not in sides_at(b))
    return ok


@dataclass
class TileInfo:
    tile_u16:    int
    metatile_id: int
    elevation:   int
    collision:   int   # bits 10-11, supplementary hint
    passable:    bool  # True = ordinary ground floor (whether a STEP is possible depends on both tiles: step_kind)
    is_water:    bool  # True = water tile (needs Surf)


class TilemapReader:
    decks: set = frozenset()       # bridge-deck / ramp tiles of the map last read by passable_grid (see bridge_tiles)
    ramps: set = frozenset()
    _sides: dict | None = None     # (x, y) -> the sides of that tile the game will not let a step cross, filled as paths ask (refresh() empties it)

    def __init__(self, client: "NativeMGBAClient"):
        self.client = client
        self._map_ptr:        int | None = None
        self._layout_ptr:     int | None = None
        self._attr_primary:   int | None = None   # primary tileset metatileAttributes*
        self._attr_secondary: int | None = None   # secondary tileset metatileAttributes*
        self._width:          int | None = None
        self._height:         int | None = None

    def refresh(self) -> bool:
        """
        Re-read MapLayout from gMapHeader. Call after every map transition
        (i.e. whenever map_bank or map_id changes between state reads).
        """
        self._sides = {}
        try:
            layout_ptr = self.client.read32(Addr.MAP_HEADER)
            if not (0x08000000 <= layout_ptr < 0x0A000000):
                return False
            self._layout_ptr = layout_ptr
            self._width   = self.client.read32(layout_ptr)
            self._height  = self.client.read32(layout_ptr + 4)
            self._map_ptr = self.client.read32(layout_ptr + 0x0C)
            # Cache the two tilesets' metatileAttributes pointers so a behavior
            # lookup is 2 reads (map entry + attribute) instead of 4 — pathfinding
            # queries behavior across many tiles per call.
            self._attr_primary   = self._attr_ptr(layout_ptr + 0x10)
            self._attr_secondary = self._attr_ptr(layout_ptr + 0x14)
            self._refresh_live()
            return True
        except Exception:
            logger.warning("tilemap refresh failed", exc_info=True)
            return False

    _live_ptr: int | None = None
    _live_stride: int = 0

    def _refresh_live(self) -> None:
        """Locate the game's EWRAM copy of the map (it, not the ROM, reflects opened doors/switches)."""
        self._live_ptr = None
        try:
            bw = self.client.read32(Addr.BACKUP_MAP_LAYOUT)
            bh = self.client.read32(Addr.BACKUP_MAP_LAYOUT + 4)
            bp = self.client.read32(Addr.BACKUP_MAP_LAYOUT + 8)
            if (bw == self._width + 15 and bh == self._height + 14
                    and 0x02000000 <= bp < 0x02040000):
                self._live_ptr, self._live_stride = bp, bw
        except Exception:
            self._live_ptr = None

    def _entry(self, x: int, y: int) -> int:
        """The u16 map entry at (x, y): live EWRAM copy when available, else ROM."""
        if self._live_ptr is not None:
            return self.client.read16(self._live_ptr + ((y + 7) * self._live_stride + (x + 7)) * 2)
        return self.client.read16(self._map_ptr + (y * self._width + x) * 2)

    def _attr_ptr(self, tileset_field_addr: int) -> int | None:
        """Read Tileset* at the layout field, then its metatileAttributes ptr."""
        try:
            tileset = self.client.read32(tileset_field_addr)
            if not (0x08000000 <= tileset < 0x0A000000):
                return None
            attr = self.client.read32(tileset + 0x14)
            return attr if 0x08000000 <= attr < 0x0A000000 else None
        except Exception:
            logger.warning("tileset metatileAttributes read failed", exc_info=True)
            return None

    @property
    def ready(self) -> bool:
        return self._map_ptr is not None

    # Metatile behavior (MB_*) — tells tall grass and one-way ledges apart from
    # plain floor/wall. Structs (pokefirered global.fieldmap.h): MapLayout +0x10/+0x14
    # = primary/secondary Tileset; Tileset +0x14 = metatileAttributes (u32 array);
    # metatile id = map[] entry & 0x3FF; ids <640 use the primary tileset, else the
    # secondary (id-640). Behavior is bits 0-8 of the attribute (mask 0x1FF, shift 0 —
    # verified against src/fieldmap.c sMetatileAttrMasks).
    _TALL_GRASS = 0x02
    # One-way ledge behaviors → the D-pad direction you jump when crossing them
    # (MB_JUMP_EAST/WEST/NORTH/SOUTH = 0x38–0x3B).
    _LEDGE_DIRS = {0x38: "Right", 0x39: "Left", 0x3A: "Up", 0x3B: "Down"}

    def metatile_behavior(self, x: int, y: int) -> int | None:
        """MB_* behavior of tile (x, y), or None on error / out of bounds."""
        if self._map_ptr is None or self._width is None:
            return None
        if not (0 <= x < self._width and 0 <= y < self._height):
            return None
        try:
            mid = self._entry(x, y) & 0x3FF
            if mid < 640:
                attr_arr, idx = self._attr_primary, mid
            else:
                attr_arr, idx = self._attr_secondary, mid - 640
            if attr_arr is None:
                return None
            return self.client.read32(attr_arr + idx * 4) & 0x1FF   # behavior bits
        except Exception:
            logger.warning("metatile behavior read failed at (%d, %d)", x, y, exc_info=True)
            return None

    def side_ok(self, a: tuple, b: tuple) -> bool:
        """May a step go from tile `a` to the adjacent tile `b`, as far as one-sided edges go? See side_step_ok."""
        if self._sides is None:
            self._sides = {}

        def at(tile):
            if tile not in self._sides:
                self._sides[tile] = BLOCKED_SIDES.get(self.metatile_behavior(*tile), "")
            return self._sides[tile]
        return side_step_ok(at)(a, b)

    def is_tall_grass(self, x: int, y: int) -> bool:
        return self.metatile_behavior(x, y) == self._TALL_GRASS

    _ENCOUNTER_LAND = 1          # TILE_ENCOUNTER_LAND: the metatile attribute (bits 24-26) that makes a step roll for a wild Pokémon

    def encounter_type(self, x: int, y: int) -> int | None:
        """The metatile's encounter type (0 none, 1 land, 2 water), or None on error / out of bounds. Cave and building floors carry it where tall grass would."""
        if self._map_ptr is None or self._width is None or not (0 <= x < self._width and 0 <= y < self._height):
            return None
        try:
            mid = self._entry(x, y) & 0x3FF
            attr_arr, idx = (self._attr_primary, mid) if mid < 640 else (self._attr_secondary, mid - 640)
            if attr_arr is None:
                return None
            return (self.client.read32(attr_arr + idx * 4) >> 24) & 0x7
        except Exception:
            logger.warning("metatile encounter type read failed at (%d, %d)", x, y, exc_info=True)
            return None

    def is_land_encounter_tile(self, x: int, y: int) -> bool:
        return self.encounter_type(x, y) == self._ENCOUNTER_LAND

    def land_encounter_tiles(self) -> list[tuple[int, int]]:
        """Every tile of the current map where a step can start a wild battle (cave / mansion floors — the maps with no tall grass)."""
        if self._width is None or self._height is None:
            return []
        return [(x, y) for y in range(self._height) for x in range(self._width) if self.encounter_type(x, y) == self._ENCOUNTER_LAND]

    def ledge_dir(self, x: int, y: int) -> str | None:
        """If (x, y) is a one-way ledge, the D-pad direction you jump across it
        ('Up'/'Down'/'Left'/'Right'); else None. You approach a ledge from the tile
        behind it and a single press in that direction hops 2 tiles over it."""
        return self._LEDGE_DIRS.get(self.metatile_behavior(x, y))

    # Warps that fire on a PRESS while you stand on the tile, not on stepping onto it (field_control_avatar.c TryArrowWarp): the arrow warps (MB_EAST/WEST/NORTH/SOUTH_ARROW_WARP
    # 0x62-0x65) take their own direction, the directional stairs (MB_UP/DOWN_RIGHT/LEFT_STAIR_WARP 0x6C-0x6F) East or West.
    _WARP_PRESS = {0x62: "Right", 0x63: "Left", 0x64: "Up", 0x65: "Down", 0x6C: "Right", 0x6D: "Left", 0x6E: "Right", 0x6F: "Left"}

    def warp_press(self, x: int, y: int) -> str | None:
        """The D-pad direction to press while standing on warp tile (x, y) for it to fire (a staircase, an arrow mat), or None for an ordinary door / mat that fires on entry."""
        return self._WARP_PRESS.get(self.metatile_behavior(x, y))

    # MB_CAVE_DOOR .. MB_DOWN_LEFT_STAIR_WARP (0x60-0x6F: cave door, ladder, arrow warps, fall / regular / door warps, escalators, directional stairs) and MB_UNION_ROOM_WARP:
    # a map's warp EVENT list also holds tiles that sit on plain floor or wall (the Celadon Dept. Store's 1F lists (1,15) and (3,15) beside the real exit (2,14)).
    _REAL_WARP_BEHAVIORS = frozenset(range(0x60, 0x70)) | {0x71}

    def is_real_warp(self, x: int, y: int) -> bool:
        """True when the metatile at (x, y) is one the game actually warps from (a door, arrow mat, stairs, ladder …) — not just a warp-event coordinate."""
        return self.metatile_behavior(x, y) in self._REAL_WARP_BEHAVIORS

    _SPIN_ARROWS = frozenset({0x54, 0x55, 0x56, 0x57})          # MB_SPIN_RIGHT / LEFT / UP / DOWN (Silph Co., Rocket Hideout, Viridian Gym)

    _SPIN_DIRS = {0x54: "Right", 0x55: "Left", 0x56: "Up", 0x57: "Down"}

    def spin_map(self) -> dict[tuple[int, int], str]:
        """{(x, y): direction} for every arrow tile on the current map (see spin_tiles)."""
        if self._width is None or self._height is None:
            return {}
        out = {}
        for y in range(self._height):
            for x in range(self._width):
                d = self._SPIN_DIRS.get(self.metatile_behavior(x, y))
                if d:
                    out[(x, y)] = d
        return out

    def spin_stops(self) -> set[tuple[int, int]]:
        """STOP tiles (MB_STOP_SPINNING, 0x58): where a slide ends."""
        if self._width is None or self._height is None:
            return set()
        return {(x, y) for y in range(self._height) for x in range(self._width) if self.metatile_behavior(x, y) == 0x58}

    MB_ICE, MB_CRACKED_ICE = 0x23, 0x27

    def _behavior_tiles(self, behaviour: int) -> set[tuple[int, int]]:
        if self._width is None or self._height is None:
            return set()
        return {(x, y) for y in range(self._height) for x in range(self._width) if self.metatile_behavior(x, y) == behaviour}

    def ice_tiles(self) -> set[tuple[int, int]]:
        """Slippery ice (Icefall Cave): stepping onto it slides the player on until plain floor or a wall."""
        return self._behavior_tiles(self.MB_ICE)

    def cracked_ice_tiles(self) -> set[tuple[int, int]]:
        """Thin ice that has been stepped on once: the next step falls through to the floor below."""
        return self._behavior_tiles(self.MB_CRACKED_ICE)

    def spin_tiles(self) -> set[tuple[int, int]]:
        """Arrow ("spinner") tiles on the current map: stepping on one slides you along its arrow until something stops you — a
        planner that treats them as plain floor loses control of the player mid-route."""
        if self._width is None or self._height is None:
            return set()
        return {(x, y) for y in range(self._height) for x in range(self._width)
                if self.metatile_behavior(x, y) in self._SPIN_ARROWS}

    def grass_tiles(self) -> list[tuple[int, int]]:
        """All tall-grass tiles on the current map (for grind to walk to/stay on)."""
        if self._width is None or self._height is None:
            return []
        out = []
        for y in range(self._height):
            for x in range(self._width):
                if self.metatile_behavior(x, y) == self._TALL_GRASS:
                    out.append((x, y))
        return out

    def read_tile(self, x: int, y: int) -> TileInfo | None:
        """Return TileInfo for map tile (x, y), or None on error / out-of-bounds."""
        if not self.ready:
            self.refresh()
        if self._map_ptr is None:
            return None
        if not (0 <= x < self._width and 0 <= y < self._height):
            return None
        try:
            tile = self._entry(x, y)
            elev = (tile >> 12) & 0xF
            return TileInfo(
                tile_u16    = tile,
                metatile_id = tile & 0x3FF,
                elevation   = elev,
                collision   = (tile >> 10) & 0x3,
                passable    = elev == ELEV_FLOOR and not (tile >> 10) & 0x3,
                is_water    = elev == ELEV_WATER,
            )
        except Exception:
            logger.warning("tile read failed at (%d, %d)", x, y, exc_info=True)
            return None

    _MAX_WARPS = 64          # a sanity cap on a misread count. The most any map has is 33 (Saffron Gym's teleport pads): at 16 half of them read as plain floor

    def read_warps(self) -> list[tuple[int, int]]:
        """Warp (door/stairs/exit) tile coordinates on the current map.

        These are in the same coordinate space as the player position, so the
        agent can walk onto one to change maps. Read from gMapHeader.events:
          gMapHeader (Addr.MAP_HEADER): +0x00 mapLayout, +0x04 mapEvents.
          MapEvents: +0x01 warpCount(u8), +0x08 warps ptr.
          WarpEvent (8 bytes): x(s16 @0), y(s16 @2), elevation, warpId, mapNum, mapGroup.
        Most indoor maps have 1-3 warps (the exit); returns [] on any read error.
        """
        try:
            events = self.client.read32(Addr.MAP_HEADER + 0x04)
            if not (0x02000000 <= events < 0x03100000 or 0x08000000 <= events < 0x0A000000):
                return []
            count     = self.client.read8(events + 0x01)
            warps_ptr = self.client.read32(events + 0x08)
            out = []
            for i in range(min(count, self._MAX_WARPS)):
                base = warps_ptr + i * 8
                out.append((self.client.read16(base), self.client.read16(base + 2)))
            return out
        except Exception:
            logger.warning("warp read failed", exc_info=True)
            return []

    def passable_grid(self, surf: bool = False, levels: bool = False):
        """Snapshot the whole map's passability in one bulk read.

        Returns (grid, width, height) where grid[y][x] is True if walkable, or
        (None, 0, 0) on error. With levels=True raised ground counts as floor too (every elevation but water), and `level_step_ok` says which neighbours a step can
        really go between — for hills whose way through climbs stairs (Ruin Valley, Sevii). With surf=True water tiles (elevation 1) are walkable too — used
        while the player is surfing (the shoreline still counts as floor). Reading the map[] array once is far cheaper than a
        per-tile read for A* over a 24×20+ map.
        """
        if not self.ready:
            self.refresh()
        if self._map_ptr is None:
            return None, 0, 0
        w, h = self._width, self._height
        try:
            if self._live_ptr is not None:           # live copy (padded): gather the w*h interior
                stride = self._live_stride
                big = self.client.read_range(self._live_ptr, stride * (h + 14) * 2)
                raw = b"".join(big[((y + 7) * stride + 7) * 2:((y + 7) * stride + 7 + w) * 2]
                               for y in range(h))
            else:
                raw = self.client.read_range(self._map_ptr, w * h * 2)
        except Exception:
            logger.warning("passable grid read failed", exc_info=True)
            return None, 0, 0
        if len(raw) < w * h * 2:
            return None, 0, 0
        # Opened barriers (Pokémon Mansion, Silph card-key doors) become elevation-0 / collision-0 tiles —
        # walkable, but plain elevation-0 tiles elsewhere are void/wall. Tell them apart by "this tile was
        # changed by a script": live entry != the ROM's original entry.
        rom = None
        if self._live_ptr is not None:
            try:
                rom = self.client.read_range(self._map_ptr, w * h * 2)
            except Exception:
                rom = None
        grid = [[False] * w for _ in range(h)]
        elevation = [[(raw[(y * w + x) * 2 + 1] >> 4) & 0xF for x in range(w)] for y in range(h)]
        self.elevation = elevation
        for y in range(h):
            row = grid[y]
            base = y * w * 2
            for x in range(w):
                i = base + x * 2
                elev = ((raw[i] | (raw[i + 1] << 8)) >> 12) & 0xF
                coll = ((raw[i] | (raw[i + 1] << 8)) >> 10) & 0x3
                # collision bits != 0 are walls whatever the elevation (closed barriers, boulder pits)
                opened = (rom is not None and elev == ELEV_WALL and len(rom) > i + 1
                          and (rom[i] != raw[i] or rom[i + 1] != raw[i + 1]))
                if levels:
                    row[x] = coll == 0 and (elev != ELEV_WATER or surf)
                else:
                    row[x] = coll == 0 and (elev == ELEV_FLOOR or opened or (surf and elev == ELEV_WATER))
        decks, ramps = bridge_tiles(lambda x, y: raw[(y * w + x) * 2] | (raw[(y * w + x) * 2 + 1] << 8), w, h)
        for x, y in decks | ramps:
            grid[y][x] = True
        self.decks, self.ramps = decks, ramps
        return grid, w, h

    def level_step_ok(self, a: tuple, b: tuple) -> bool:
        """The game's elevation rule between two neighbours: same height, or one of them is a stair / universal tile (0 or 15). Water and ground floor join (mounting Surf)."""
        ea, eb = self.elevation[a[1]][a[0]], self.elevation[b[1]][b[0]]
        return ea == eb or ea in (ELEV_WALL, ELEV_ANY) or eb in (ELEV_WALL, ELEV_ANY) or {ea, eb} == {ELEV_WATER, ELEV_FLOOR}

    # Gen III connection direction codes (gMapHeader.connections).
    _CONN_DIR = {1: "South", 2: "North", 3: "West", 4: "East", 5: "Dive", 6: "Emerge"}

    def read_connections(self) -> list[dict]:
        """Adjacent-map connections for the current map: which edge leads where.

        Town/route exits are seamless map connections (walking off the edge loads
        the neighbour), NOT warp tiles — the tilemap just shows the border, so the
        agent can't see them without this. Read from gMapHeader.connections:
          gMapHeader +0x0C -> MapConnections{ s32 count; MapConnection* }.
          MapConnection (12 bytes): direction(u8 @0), offset(s32 @4),
                                    mapGroup(u8 @8), mapNum(u8 @9).
        Returns [{direction, offset, map_bank, map_id}], [] on error / none.
        """
        try:
            conns = self.client.read32(Addr.MAP_HEADER + 0x0C)
            if not (0x08000000 <= conns < 0x0A000000 or 0x02000000 <= conns < 0x03100000):
                return []
            count = self.client.read32(conns + 0)
            arr   = self.client.read32(conns + 4)
            out = []
            for i in range(min(count, 8)):
                b = arr + i * 12
                offset = self.client.read32(b + 4)
                if offset >= 2 ** 31:
                    offset -= 2 ** 32
                out.append({
                    "direction": self._CONN_DIR.get(self.client.read8(b), "?"),
                    "offset": offset,
                    "map_bank": self.client.read8(b + 8),
                    "map_id": self.client.read8(b + 9),
                })
            return out
        except Exception:
            logger.warning("map connections read failed", exc_info=True)
            return []

    _UNDEFINED = 0x3FF                       # MAPGRID_UNDEFINED: the padding round a map where no neighbour is connected
    _STEP = {"N": (0, -1, "Up"), "S": (0, 1, "Down"), "W": (-1, 0, "Left"), "E": (1, 0, "Right")}
    _OPEN = ("floor", "ledge", "map edge")

    def step_kind(self, x: int, y: int, side: str) -> str:
        """What a step from (x, y) towards `side` (N/S/E/W) meets, by the game's own rule (GetCollisionAtCoords): "floor", "ledge" (a one-way hop), "map edge" (the next map),
        "water" (needs Surf), "wall" or "oob". Raised ground is floor to someone standing on it and a wall from below; a stair (elevation 0) joins the two. NPCs are not looked at."""
        dx, dy, button = self._STEP[side]
        tx, ty = x + dx, y + dy
        if not self.ready or not (0 <= x < self._width and 0 <= y < self._height):
            return "oob"
        inside = 0 <= tx < self._width and 0 <= ty < self._height
        if not inside and self._live_ptr is None:
            return "oob"
        try:
            here, there = self._entry(x, y), self._entry(tx, ty)
        except Exception:
            logger.warning("step read failed at (%d, %d)", x, y, exc_info=True)
            return "oob"
        if not inside and there & 0x3FF == self._UNDEFINED:
            return "oob"
        if inside and self.ledge_dir(tx, ty) == button:
            return "ledge"
        if (there >> 10) & 0x3 or (inside and not self.side_ok((x, y), (tx, ty))):
            return "wall"
        a, b = (here >> 12) & 0xF, (there >> 12) & 0xF
        level = a == b or a in (ELEV_WALL, ELEV_ANY) or b in (ELEV_WALL, ELEV_ANY) or (a, b) == (ELEV_WATER, ELEV_FLOOR)
        if not level:
            return "water" if b == ELEV_WATER else "wall"
        return "floor" if inside else "map edge"

    def passable_directions(self, x: int, y: int) -> dict[str, bool]:
        """Return {N/S/E/W: can_walk} for each cardinal direction from (x, y)."""
        return {side: self.step_kind(x, y, side) in self._OPEN for side in self._STEP}

    def surroundings_str(self, x: int, y: int) -> str:
        """
        Compact one-line summary for the agent observation.
        Example: "N:floor S:wall W:water E:floor"
        A way out is called one: "exit" is the direction to press on the arrow mat or staircase we stand on, "door" a door in that direction (both are walls to the collision map).
        """
        doors = {w for w in self.read_warps() if self.is_real_warp(*w)} if self.ready else set()
        press = self.warp_press(x, y) if (x, y) in doors else None

        def kind(side):
            dx, dy, button = self._STEP[side]
            if button == press:
                return "exit"
            return "door" if (x + dx, y + dy) in doors else self.step_kind(x, y, side)
        return " ".join(f"{side}:{kind(side)}" for side in self._STEP)
