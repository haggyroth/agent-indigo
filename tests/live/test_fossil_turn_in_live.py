"""quest('fossil') on the real game, every way in: each of the three fossils, both in turn, and picking the revival up again after wandering off. One quest call each, no retries."""
import json

import pytest

HELIX, DOME, AMBER = (0x273, 357), (0x272, 358), (0x25E, 354)
OMANYTE, KABUTO, AERODACTYL = 138, 140, 142
REVIVED = {OMANYTE: 0x2ED, KABUTO: 0x2EC, AERODACTYL: 0x2EE}
CINNABAR, ROOM = (3, 8), (12, 4)


def _staged(live, *fossils):
    """On Cinnabar owning exactly `fossils`: the fixture's own save already holds the Helix Fossil, so the flags the scientist reads are set both ways."""
    live.load("vermilion")
    live.fly_to("Cinnabar Island", key_items=tuple(item for _flag, item in fossils))
    owned = {flag for flag, _item in fossils}
    for flag, _item in (HELIX, DOME, AMBER):
        live.set_flag(flag, flag in owned)


def _quest(live, what):
    return live.c._execute("quest", json.dumps({"name": what, "auto_trainers": False}))


def _revived(live):
    return {species for species, flag in REVIVED.items() if live.r.read_flag(flag)}


@pytest.mark.parametrize("owned,asked,species", [
    ((HELIX,), "fossil helix nonick", OMANYTE),
    ((DOME,), "fossil dome nonick", KABUTO),
    ((AMBER,), "fossil nonick", AERODACTYL),
    ((HELIX, AMBER), "fossil helix nonick", OMANYTE),
    ((DOME, AMBER), "fossil dome nonick", KABUTO),
    ((DOME, AMBER), "fossil amber nonick", AERODACTYL),
], ids=["helix", "dome", "amber-unnamed", "helix-of-two", "dome-of-two", "amber-after-dome"])
def test_the_fossil_asked_for_is_the_one_revived(live, owned, asked, species):
    _staged(live, *owned)
    out = _quest(live, asked)
    assert _revived(live) == {species}, out
    assert live.nicknames_of(species), out
    assert live.r.detect_context().name == "OVERWORLD", out


def test_the_mt_moon_quest_points_at_the_turn_in_until_it_is_done(live):
    _staged(live, HELIX)
    live.set_flag(0x232)                                    # FLAG_GOT_FOSSIL_FROM_MT_MOON
    assert "quest('fossil')" in _quest(live, "mt_moon_fossil")
    _quest(live, "fossil nonick")
    assert "quest('fossil')" not in _quest(live, "mt_moon_fossil")


def test_two_fossils_are_revived_by_two_calls(live):
    _staged(live, HELIX, AMBER)
    out = _quest(live, "fossil nonick")
    assert _revived(live) == {OMANYTE}, out
    out = _quest(live, "fossil nonick")
    assert _revived(live) == {OMANYTE, AERODACTYL}, out
    assert "No fossil to revive" in _quest(live, "fossil nonick")


def _hand_over(live, row, rows):
    c = live.c
    assert c._go_to_map_tuple(ROOM, "map:12,4", "test") is None
    assert c._talk_scientist()
    assert c._fossil_list_pick(row, rows=rows)
    c._fossil_dialogue()
    assert live.r.read_var(0x406A) == 1


def test_it_resumes_from_inside_the_room_right_after_the_hand_over(live):
    _staged(live, AMBER)
    _hand_over(live, 0, rows=2)
    out = _quest(live, "fossil amber nonick")
    assert _revived(live) == {AERODACTYL}, out


def test_it_resumes_from_another_town_with_the_fossil_still_in_the_machine(live):
    _staged(live, AMBER)
    _hand_over(live, 0, rows=2)
    live.c._walk_to(7, 9)
    live.c._advance_to_control(tries=30)
    assert live.c._go_to_map_tuple(CINNABAR, "map:3,8", "test") is None
    live.fly_to("Pewter City")
    live.patch_mon(0, moves=[19, 57, 33, 0], pps=[15, 15, 35, 0])       # keep Fly: the quest has to get itself back to the island
    out = _quest(live, "fossil amber nonick")
    assert _revived(live) == {AERODACTYL}, out


def test_asking_for_the_amber_with_the_helix_still_in_the_machine_brings_back_both(live):
    _staged(live, HELIX, AMBER)
    _hand_over(live, 0, rows=3)
    out = _quest(live, "fossil amber nonick")
    assert _revived(live) == {OMANYTE, AERODACTYL}, out
    assert "already in the machine" in out, out
