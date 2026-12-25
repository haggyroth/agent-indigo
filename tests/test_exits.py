"""Which way out the model is told: every map of the game, from the tiles the game itself warps from (agent.exits)."""
import json
import os
import re
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from agent import exits
from game.pathfinding import working_exits
from game.tilemap_reader import TilemapReader
from knowledge.map_graph import MAP_WARPS

WARDEN = (11, 7)


def _tm(warps, real):
    return NS(read_warps=lambda: list(warps), is_real_warp=lambda x, y: (x, y) in real)


def test_the_wardens_house_names_the_arrow_mat_not_the_wall_beside_it():
    line = exits.exit_line(WARDEN, (6, 5), _tm([(5, 10), (6, 9), (7, 10)], {(6, 9)}))
    assert "(6,9) → Fuchsia City [outside]" in line and "walk_to(6, 9)" in line and "(5,10)" not in line and "(7,10)" not in line


def test_a_wide_doorway_is_one_exit_and_two_doorways_are_two():
    every = [(3, 8), (4, 8), (5, 8), (10, 2)]
    assert working_exits(every, lambda x, y: True) == [(4, 8), (10, 2)]
    assert working_exits([(4, 1), (5, 1)], lambda x, y: True, {(4, 1): (1, 1), (5, 1): (1, 2)}) == [(4, 1), (5, 1)]        # side by side, but they lead to different places
    assert working_exits([(6, 12), (6, 2)], lambda x, y: False) == [(6, 12), (6, 2)]                                    # a room the script moves you out of: the list is all there is


def test_upstairs_the_way_to_the_street_is_named():
    here = next(m for m, w in MAP_WARPS.items() if m == (10, 1))                                                        # Celadon Dept. Store 2F: only stairs
    tiles = [(x, y) for x, y, _d in MAP_WARPS[here]]
    line = exits.exit_line(here, (6, 6), _tm(tiles, set(tiles)))
    assert "No door on this floor leads outside" in line and "go_to('Celadon City')" in line and "[outside]" not in line


def _decomp():
    path = Path(os.path.expanduser(os.environ.get("POKEFIRERED", "~/Projects/pokefirered")))
    return path if (path / "data" / "maps" / "map_groups.json").is_file() else None


def _indoor_maps(pf):
    """((bank, id), name, warp tiles, those the game warps from) of every map that is not a town or route."""
    layouts = {l["id"]: l for l in json.loads((pf / "data/layouts/layouts.json").read_text())["layouts"] if "id" in l}
    attr_file = dict(re.findall(r'(gMetatileAttributes_\w+)\[\] = INCBIN_U32\("([^"]+)"\)', (pf / "src/data/tilesets/metatiles.h").read_text()))
    tileset = dict(re.findall(r"const struct Tileset (gTileset_\w+) =\s*\{.*?\.metatileAttributes = (\w+)", (pf / "src/data/tilesets/headers.h").read_text(), re.S))
    attrs = {t: (pf / attr_file[a]).read_bytes() for t, a in tileset.items() if a in attr_file}
    groups = json.loads((pf / "data/maps/map_groups.json").read_text())
    for bank, group in enumerate(g for g in groups["group_order"] if g.startswith("gMapGroup_")):
        for num, name in enumerate(groups[group]):
            if bank == exits.OUTDOOR_BANK or not MAP_WARPS.get((bank, num)):
                continue
            m = json.loads((pf / "data/maps" / name / "map.json").read_text())
            lay = layouts[m["layout"]]
            blocks = (pf / lay["blockdata_filepath"]).read_bytes()

            def behaviour(x, y):
                tile = int.from_bytes(blocks[2 * (y * lay["width"] + x):][:2], "little") & 0x3FF
                table, i = (attrs[lay["primary_tileset"]], tile) if tile < 640 else (attrs[lay["secondary_tileset"]], tile - 640)
                return int.from_bytes(table[4 * i:4 * i + 4], "little") & 0x1FF
            warps = [(w["x"], w["y"]) for w in m["warp_events"]]
            yield (bank, num), name, warps, {t for t in warps if behaviour(*t) in TilemapReader._REAL_WARP_BEHAVIORS}


def test_every_indoor_map_of_the_game_names_only_exits_that_work():
    pf = _decomp()
    if pf is None:
        if os.environ.get("REQUIRE_DECOMP") == "1":
            pytest.fail("REQUIRE_DECOMP=1 but no pret/pokefirered checkout was found (POKEFIRERED)")
        pytest.skip("no pret/pokefirered checkout (set POKEFIRERED=<path>)")
    seen = 0
    for here, name, warps, real in _indoor_maps(pf):
        if not real:
            assert name.startswith("PokemonLeague_"), name                      # only the League's rooms move the player by script alone
            assert "open when its battle is won" in exits.exit_line(here, warps[0], _tm(warps, real)), name
            continue
        seen += 1
        found = exits.find_exits(here, _tm(warps, real))
        assert {e.tile for e in found} <= real, name
        leads = {(x, y): d for x, y, d in MAP_WARPS[here] if (x, y) in real}
        assert set(leads.values()) <= {e.dest for e in found}, name             # no way out is left unsaid
        if name.startswith(("NavelRock", "BirthIsland")):                       # event islands: a ship is the only way off
            continue
        for tile in real:                                                       # from the doorstep of every way in
            best, town = exits.way_out(here, tile, found)
            if leads:
                assert best is not None and best.tile in real and town, (name, tile)
    assert seen > 300
