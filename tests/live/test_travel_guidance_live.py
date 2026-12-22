"""Travel guidance against the real game: the PC trip ends at a PC, every warp of Saffron Gym is seen, and the Tiles hint is what a press really does."""
import json
import random

from game.state import GameContext
from knowledge.map_graph import MAP_KIND
from knowledge.map_graph_data import MAP_WARPS

PAD = {"N": (0, -1, "Up"), "S": (0, 1, "Down"), "W": (-1, 0, "Left"), "E": (1, 0, "Right")}


def test_the_pc_trip_from_pallet_ends_at_a_pokemon_center(live):
    """In Pallet the nearest "Pokémon Center" is Mom's house, which has no PC: pc() went there again on every call."""
    live.load("post_hof_played")
    c, party = live.c, len(live.r.read_party())
    assert tuple(live.r.read_current_map()) == (3, 0)
    healer, name_shown = c._resolve_destination("Pokemon Center")
    assert healer == (4, 0)                                            # to heal, Mom's house is the nearest
    name = "Wigglytuff"                                                # carries no HM the story needs
    out = ""
    for _ in range(6):
        if live.r.detect_context() == GameContext.IN_BATTLE:
            c._execute("flee_battle", "{}")
            continue
        out = c._execute("pc", json.dumps({"action": "deposit", "pokemon": name}))
        assert tuple(live.r.read_current_map()) != (4, 0), out
        if len(live.r.read_party()) < party:
            break
    assert len(live.r.read_party()) == party - 1 and MAP_KIND.get(tuple(live.r.read_current_map())) == "pokecenter", out
    assert "Mom" in name_shown                                         # and it goes under its own name


def test_every_teleport_pad_of_saffron_gym_is_read(live):
    live.load("post_hof_played")
    for _ in range(4):
        live.c._execute("go_to", json.dumps({"destination": "map:14,3"}))
        if tuple(live.r.read_current_map()) == (14, 3):
            break
    assert tuple(live.r.read_current_map()) == (14, 3)
    live.c.tilemap.refresh()
    assert sorted(live.c.tilemap.read_warps()) == sorted((x, y) for x, y, _d in MAP_WARPS[(14, 3)]) and len(MAP_WARPS[(14, 3)]) == 33


def _start(live, fixture):
    """Load `fixture` and step west: the Victory Road one stands on a ladder, where no press is comparable."""
    live.load(fixture)
    live.m.hold("Left", 16)
    live.m.tick(24)


def test_the_tiles_hint_is_what_a_press_does(live):
    """Victory Road 2F's raised ground read as wall on every side; Route 10's edge as out of bounds."""
    rng, checked, raised = random.Random(3), 0, 0
    for fixture in ("vr_2f_after_plateau", "route10_north"):
        _start(live, fixture)
        for _ in range(45):
            tm, here = live.c.tilemap, tuple(live.r.read_current_map())
            tm.refresh()
            x, y = live.r.read_player_pos()
            side = rng.choice("NSWE")
            dx, dy, button = PAD[side]
            warps = tm.read_warps()
            if (x + dx, y + dy) in live.c._npc_tiles() or (x, y) in warps or (x + dx, y + dy) in warps:
                continue
            says, info = tm.passable_directions(x, y)[side], tm.read_tile(x, y)
            moved = False
            for _press in range(2):                                   # a wild battle starting swallows the first press
                live.m.hold(button, 16)
                live.m.tick(24)
                moved = live.r.read_player_pos() != (x, y) or tuple(live.r.read_current_map()) != here
                if moved or not says:
                    break
                live.m.tick(90)
                if live.r.detect_context() != GameContext.OVERWORLD:
                    break
            if live.r.detect_context() != GameContext.OVERWORLD:
                _start(live, fixture)
                continue
            assert says == moved, (fixture, here, (x, y), side, tm.surroundings_str(x, y), moved)
            checked += 1
            raised += info.elevation == 4
    assert checked >= 50 and raised, (checked, raised)
