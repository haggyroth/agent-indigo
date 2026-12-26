"""What the model is told about exits, boulders, finds and wild Pokémon, checked against the running game."""
import json

import pytest

from game.state import GameContext
from game.constants import Addr, SPECIES_NAMES
from game.memory_reader import checksum_ok

WARDENS_HOUSE, ANNE_ROOM, MANSION_B1F = (11, 7), (1, 13), (1, 62)
STRENGTH = 70


def _tool(live, name, **args):
    live.c.tilemap.refresh()
    return live.c._execute(name, json.dumps(args))


def _enter_wardens_house(live, strength: bool):
    live.load("vermilion")
    live.set_badges(0xFF)
    live.patch_mon(0, moves=[STRENGTH if strength else 33, 22, 0, 0], pps=[15, 25, 0, 0])
    live.warp_to(WARDENS_HOUSE, 6, 8)
    live.c.tilemap.refresh()


def test_the_exit_the_model_is_shown_is_the_one_that_works(live):
    _enter_wardens_house(live, strength=False)
    from agent import exits
    line = exits.exit_line(WARDENS_HOUSE, live.r.read_player_pos(), live.c.tilemap)
    assert "(6,9) → Fuchsia City [outside]" in line and "walk_to(6, 9)" in line, line
    out = _tool(live, "walk_to", x=6, y=9)
    assert tuple(live.r.read_current_map()) == (3, 7), out


def test_a_dead_doorway_tile_still_gets_the_model_out(live):
    _enter_wardens_house(live, strength=False)
    out = _tool(live, "walk_to", x=5, y=10)
    assert tuple(live.r.read_current_map()) == (3, 7) and "working tile is (6,9)" in out, out


def test_the_boulder_is_pushed_and_the_item_behind_it_named(live):
    _enter_wardens_house(live, strength=True)
    from agent import obstacles
    line = " ".join(obstacles.item_lines(live.r, live.c.tilemap, live.r.read_item_ball_tiles()))
    assert "(11,5)" in line and "Strength boulder at (11,6)" in line and "for you" in line, line
    out = _tool(live, "pick_up_items")
    assert "Rare Candy" in out, out


def test_without_strength_the_boulder_is_the_reason_given(live):
    _enter_wardens_house(live, strength=False)
    for out in (_tool(live, "pick_up_items"), _tool(live, "walk_to", x=11, y=5)):
        assert "Strength boulder at (11,6)" in out and "HM04" in out, out


def test_a_tm_and_a_key_item_are_named_when_picked_up(live):
    live.load("vermilion")
    live.warp_to(ANNE_ROOM, 4, 6)
    assert "TM31 Brick Break" in _tool(live, "pick_up_items")
    live.warp_to(MANSION_B1F, 5, 8)
    assert "Secret Key" in _tool(live, "pick_up_items")


def test_a_pokemon_read_while_the_game_is_using_it_is_still_the_right_one(live):
    """The game converts a Pokémon's data in place each time it looks at it, so about one battle frame in a thousand holds a half-converted block (a wild Nidoran♀ was announced as "#371").
    Put a real battle's foe and lead into every such state: the read must not change."""
    live.load("threemon")
    assert live.wild_battle()
    live.m.tick(300)
    foe, party = live.r.read_enemy_lead(), live.r.read_party()
    assert foe.species_id in SPECIES_NAMES and foe.valid
    for addr in (Addr.ENEMY_PARTY, Addr.PARTY_DATA):
        rest = bytes(live.m.read_range(addr, 100))
        assert checksum_ok(rest)
        key = int.from_bytes(rest[0:4], "little") ^ int.from_bytes(rest[4:8], "little")
        for k in range(1, 13):                                               # the first k of the 12 words are plain
            live.m.write32(addr + 32 + 4 * (k - 1), int.from_bytes(rest[28 + 4 * k:32 + 4 * k], "little") ^ key)
            now, mine = live.r.read_enemy_lead(), live.r.read_party()
            assert (now.species_name, now.level, now.move_ids, now.ivs) == (foe.species_name, foe.level, foe.move_ids, foe.ivs), k
            assert [(p.species_name, p.move_ids, p.ivs, p.valid) for p in mine] == [(p.species_name, p.move_ids, p.ivs, True) for p in party], k
        for k in range(12):
            live.m.write32(addr + 32 + 4 * k, int.from_bytes(rest[32 + 4 * k:36 + 4 * k], "little"))


@pytest.mark.parametrize("here,item", [((1, 63), (24, 15)),            # Safari Zone Center: the nearest shores lie behind a fence, the one on the way does not
                                       ((3, 56), (3, 22)),             # Five Isle Meadow: water, land, water
                                       ((1, 109), (12, 43))])          # Berry Forest: the same, with a Cut tree
def test_an_item_across_water_is_reached_when_the_party_can_surf(live, here, item):
    live.load("post_hof")
    live.set_badges(0xFF)
    live.defeat_all_trainers()
    live.patch_mon(0, moves=[STRENGTH, 15, 249, 57], pps=[15] * 4, level=70)
    live.warp_to(here)
    live.repel()
    assert live.c._approach_adjacent(*item), (live.r.read_player_pos(), live.c._blocked_why(item, solid=True))


def test_a_battle_on_the_way_to_the_shore_is_reported_as_a_battle(live, monkeypatch):
    """The Surf search walked on to a dozen more shores during the battle and then said "no reachable shore"."""
    walks = []
    live.load("vermilion")
    live.set_badges(0xFF)
    live.patch_mon(0, moves=[STRENGTH, 15, 249, 57], pps=[15] * 4, level=70)
    monkeypatch.setattr(type(live.r), "detect_context", lambda self: GameContext.IN_BATTLE)
    monkeypatch.setattr(live.c, "_walk_to", lambda x, y: walks.append((x, y)) or "A wild battle started while walking.")
    out = live.c._surf()
    assert "battle" in out and "no reachable shore" not in out and len(walks) == 1, (out, walks)
