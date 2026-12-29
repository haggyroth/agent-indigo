"""Leaving Victory Road (live): Escape Rope out and fly, or walk out fleeing on the way — from a watched run that walked the puzzle backwards with a rope in the Bag, and ended on ten heal() and
ten flee_battle() calls in a row."""

from game.constants import Addr

DUGTRIO = 3                            # the fixture's fourth Pokémon knows Dig
VR_2F_WEST = ((1, 40), 4, 18)          # nearer the south door than the Plateau
VR_3F = ((1, 41), 16, 6)               # past the middle: the way to the Plateau is the way on


def _hurt_in_the_cave(live, monkeypatch, rope: bool, where=VR_2F_WEST):
    """The stuck run's 2F checkpoint, `where` in the cave, the Plateau visited, nothing to heal with."""
    live.load("vr_2f_stuck")
    live.strong_lead()
    live.set_flag(0x899)
    live.warp_to(*where)
    for name in ("_field_heal", "_field_cure"):
        monkeypatch.setattr(live.c, name, lambda *a, **k: [])
    live.boost_party()
    live.patch_mon(0, moves=[75, 57, 70, 19], pps=[25, 15, 15, 15])          # Razor Leaf, Surf, Strength, Fly
    live.m.unrestricted_writes = True
    live.m.write16(Addr.PARTY_DATA + 0x56, max(1, live.r.read_party()[0].max_hp // 3))
    if rope:
        live.give_item(85, 1)


def _heal(live):
    """heal(), playing any trainer the way the model would (autopilot). Wild Pokémon must never come back to us: a heal trip flees them itself."""
    out = ""
    for _ in range(8):
        if live.r.detect_context().name == "IN_BATTLE":
            assert live.m.read32(Addr.BATTLE_TYPE_FLAGS) & Addr.BATTLE_TYPE_TRAINER, out
            live.c._auto_fight()
            continue
        out = live.c._execute("heal", "{}")
        if out.startswith("Healed"):
            break
    assert out.startswith("Healed the party"), (out, live.r.read_current_map(), live.r.read_player_pos())
    return out


def test_heal_leaves_victory_road_by_escape_rope_and_flies_to_the_plateau(live, monkeypatch):
    _hurt_in_the_cave(live, monkeypatch, rope=True)
    live.patch_mon(DUGTRIO, moves=[163, 89, 222, 0], pps=[20, 10, 30, 0])          # without Dig, so the rope is the way out
    before = dict(live.r.read_items_pocket())[85]
    _heal(live)
    assert dict(live.r.read_items_pocket()).get(85, 0) == before - 1
    assert tuple(live.r.read_current_map()) == (13, 0)


def test_heal_digs_out_of_victory_road_and_keeps_the_rope(live, monkeypatch):
    _hurt_in_the_cave(live, monkeypatch, rope=True)
    before = dict(live.r.read_items_pocket())[85]
    _heal(live)
    assert dict(live.r.read_items_pocket()).get(85, 0) == before
    assert tuple(live.r.read_current_map()) == (13, 0)


def test_heal_walking_through_victory_road_never_hands_a_wild_battle_back(live, monkeypatch):
    _hurt_in_the_cave(live, monkeypatch, rope=False, where=VR_3F)
    monkeypatch.setattr(live.c, "_escape_ahead", lambda *_a: "")
    _heal(live)
    assert tuple(live.r.read_current_map()) == (13, 0)
