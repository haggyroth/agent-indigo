"""How to leave the map we are in: the doors and stairs that really work, where each one leads, and which to take for the street.

One answer for everybody who asks — the observation's EXITS line, walk_to when it is sent to a doorway tile that does nothing, go_to_map when there is no map edge to cross. They used to have
their own: the observation guessed the working tile from the doorway's shape and named a dead one in 53 of the game's indoor maps, while the walker asked the game."""
from __future__ import annotations

from dataclasses import dataclass

from game.pathfinding import working_exits
from knowledge.map_graph import MAP_WARPS, OUTDOOR_BANK, node_for, way_outside
from knowledge.navigation import MAP_NAMES, place_name

SHOWN = 8                      # exits listed at most, nearest first (a teleport maze has 33)


@dataclass(frozen=True)
class Exit:
    tile: tuple                # walk_to this one
    dest: tuple | None         # (bank, id) it leads to; None = the game decides (a lift)

    @property
    def outside(self) -> bool:
        return bool(self.dest) and self.dest[0] == OUTDOOR_BANK

    def __str__(self) -> str:
        name = (MAP_NAMES.get(self.dest) or place_name(self.dest)) if self.dest else None
        return f"({self.tile[0]},{self.tile[1]})" + (f" → {name}" if name else "") + (" [outside]" if self.outside else "")


def _far(e: Exit, pos: tuple) -> int:
    return abs(e.tile[0] - pos[0]) + abs(e.tile[1] - pos[1])


def find_exits(here: tuple, tilemap) -> list[Exit]:
    """Every doorway of the map `here`, one working tile each."""
    leads = {(x, y): tuple(dest[:2]) for x, y, dest in MAP_WARPS.get(tuple(here), [])}
    return [Exit(t, leads.get(t)) for t in working_exits(tilemap.read_warps(), tilemap.is_real_warp, leads)]


def way_out(here: tuple, pos: tuple, exits: list[Exit]) -> tuple[Exit | None, str]:
    """(the exit to take from `pos` to get out of doors, the name of the town or route it ends in). The nearest door to the street if this floor is one open room; otherwise the first step of
    the shortest way there. (None, '') when the map graph knows no way."""
    node = node_for(*here, *pos)
    street = [e for e in exits if e.outside]
    if street and len(node) == 2:                                 # not a split floor: any of its doors will do
        best = min(street, key=lambda e: _far(e, pos))
        return best, MAP_NAMES.get(best.dest) or place_name(best.dest)
    found = way_outside(node)
    if found and found[1] and found[1][0][0] == "warp":
        town, steps = found
        tile, dest = tuple(steps[0][1]), tuple(steps[0][2][:2])
        best = min((e for e in exits if e.dest == dest), key=lambda e: max(abs(e.tile[0] - tile[0]), abs(e.tile[1] - tile[1])), default=None)
        if best is not None:
            return best, MAP_NAMES.get(tuple(town)) or place_name(tuple(town))
    return (min(street, key=lambda e: _far(e, pos)), "") if street else (None, "")


def exit_line(here: tuple, pos: tuple, tilemap) -> str:
    """The EXITS line of an indoor map ('' when it has none)."""
    exits = sorted(find_exits(here, tilemap), key=lambda e: _far(e, pos))
    if not exits:
        return ""
    if not any(tilemap.is_real_warp(*e.tile) for e in exits):         # the League's rooms: no tile works by itself, the story opens the way on
        return "DOORS of this room (they open when its battle is won): " + ", ".join(map(str, exits)) + "."
    best, town = way_out(here, pos, exits)
    shown = exits[:SHOWN]
    if best and best not in shown:
        shown[-1] = best
    more = len(exits) - len(shown)
    line = "EXITS (doors / stairs that work): " + ", ".join(map(str, shown)) + (f" (+{more} more)" if more else "") + ". "
    if best is None:
        return line + f"walk_to{shown[0].tile} paths to the nearest and steps through."
    if best.outside:
        return line + f"To leave, call walk_to{best.tile} — it paths there and steps through."
    trip = f"go_to({town!r}) walks the whole way, or " if town else ""
    return line + f"No door on this floor leads outside from here: {trip}start with walk_to{best.tile}."
