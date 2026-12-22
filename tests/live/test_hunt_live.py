"""quest('hunt <species>') and grind(pokemon=…) on the real game: the travel, the walking, surfing, rock smashing and casting are real; the team and the story state are staged."""
import json

import pytest

from game.constants import Addr
from game.state import GameContext
from knowledge.growth import exp_for_level
from knowledge.growth_data import GROWTH_RATE
from live import sweep_stage
from live.sweep_stage import post_story_team

MASTER_BALL, OLD_ROD = 1, 262


def _stage(live, start: tuple) -> None:
    """A post-story team with Surf and Rock Smash on `start`, five Master Balls and an empty Pokédex."""
    post_story_team(live)
    live.set_var(0x4076, 4)
    live.set_var(0x4071, 4)
    live.set_var(0x407B, 5)
    live.set_var(0x407E, 3)                                                  # the Seagallop sails from Vermilion
    live.give_key_item(367)                                                  # Tri-Pass
    live.national_dex()
    for flag in (0x079, 0x07E, 0x091, 0x844, 0x05C):
        live.set_flag(flag)
    live.defeat_all_trainers()
    live.set_dex(0)
    sb1 = live.m.read32(Addr.SAVEBLOCK1_PTR)
    live.m.write16(sb1 + Addr.BALLS_OFFSET, MASTER_BALL)
    live.m.write16(sb1 + Addr.BALLS_OFFSET + 2, 5 ^ (live.r._encryption_key() & 0xFFFF))
    live.warp_to(*start)


def _rainbow_pass(live) -> None:
    """Islands Four to Seven are open (the whole Sevii story, up to the pass)."""
    live.set_var(0x4076, 6)
    live.give_key_item(368)
    for flag in (0x2E3, 0x2D6, 0x08E, 0x2DC, 0x089):
        live.set_flag(flag)


def _call(live, tool: str, **args) -> str:
    return live.c._execute(tool, json.dumps(args))


def _hunt(live, species: str, sid: int, calls: int = 40) -> str:
    """Call the hunt, running from every other battle, until the target is in front of us."""
    out = ""
    for _ in range(calls):
        live.heal_hp()
        out = _call(live, "quest", name=f"hunt {species}")
        if live.r.detect_context() != GameContext.IN_BATTLE:
            assert f"call quest('hunt {species}')" in out, out
            continue
        live.c._battle_settle(40)
        if live.r.read_enemy_lead().species_id == sid:
            return out
        _call(live, "flee_battle")
        if live.r.detect_context() == GameContext.IN_BATTLE:     # Shadow Tag (a wild Wobbuffet) refuses every Run
            live.c._auto_fight()
        _call(live, "advance_dialog")
    raise AssertionError(f"no {species} after {calls} calls: {out}")


HUNTS = [
    # species, id, where the call is made from, extra staging
    pytest.param("pidgey", 16, ((3, 0), 6, 8), None, id="grass"),
    pytest.param("zubat", 41, ((1, 1),), None, id="cave"),
    pytest.param("tentacool", 72, ((3, 0), 6, 8), None, id="surf"),
    pytest.param("graveler", 75, ((1, 72),), None, id="rock-smash"),
    pytest.param("magikarp", 129, ((3, 0), 6, 8), lambda live: live.give_key_item(OLD_ROD), id="old-rod"),
    pytest.param("sentret", 161, ((3, 0), 6, 8), _rainbow_pass, id="johto-by-ferry"),
]


@pytest.mark.parametrize("species,sid,start,extra", HUNTS)
def test_a_hunt_finds_its_species_and_it_can_be_caught(live, species, sid, start, extra):
    _stage(live, start)
    if extra:
        extra(live)
    out = _hunt(live, species, sid)
    assert "★" in out and species.title() in out, out
    for _ in range(4):
        _call(live, "catch", ball="Master Ball")
        if live.r.detect_context() != GameContext.IN_BATTLE:
            break
    _call(live, "advance_dialog")
    _call(live, "close_menus")
    assert live.r.read_dex_owned(sid), (out, live.r.detect_context())


def test_travel_leaves_the_pocket_behind_a_smashed_rock(live):
    """Cerulean Cave 2F: below the smashed rock at (9,13) the only way down is the ladder at (7,14). Travel aimed for ladders in other parts of the floor and never moved."""
    _stage(live, ((1, 73), 9, 12))
    live.repel()
    assert live.c._smash_rock((9, 13)) == 1
    live.c._walk_to(9, 15)
    assert tuple(live.r.read_player_pos()) == (9, 15), "not in the pocket below the rock"
    out = ""
    for _ in range(4):
        out = _call(live, "go_to", destination="map:1,72")
        if tuple(live.r.read_current_map()) == (1, 72):
            break
    assert tuple(live.r.read_current_map()) == (1, 72), out


def test_grass_that_somebody_stands_in_is_not_walked_at(live):
    """Route 6's Picnicker and Camper stand in the tall grass. Their tiles were the nearest "grass" from the path beside them, so grind stopped one short of them for good."""
    _stage(live, ((3, 24), 12, 33))
    live.repel()
    assert {(13, 32), (13, 33)} <= live.c._npc_tiles(), "the two trainers are not where this test expects them"
    live.c._walk_to(*live.c._nearest_grass())
    assert live.c._on_grind_tile(*live.r.read_player_pos()), live.r.read_player_pos()


def test_a_rock_smash_hunt_never_attacks_what_it_meets(live):
    """The rock's "use Rock Smash?" helper used to press A on into the encounter it started: FIGHT, then a move. The target was knocked out and reported as waiting to be
    caught, and other Pokemon fainted while counted as run from."""
    _stage(live, ((1, 72),))

    def spent() -> list:
        return [list(p.pp) for p in live.r.read_party()]

    before, targets = spent(), 0
    for _ in range(8):
        live.heal_hp()
        out = _call(live, "quest", name="hunt graveler")
        here = live.r.detect_context()
        if "the one you're hunting" in out:
            targets += 1
            assert here == GameContext.IN_BATTLE and live.r.read_enemy_lead().current_hp > 0, out
        if here == GameContext.IN_BATTLE:
            _call(live, "flee_battle")
            if live.r.detect_context() == GameContext.IN_BATTLE:     # Shadow Tag refuses every Run
                break
        assert spent() == before, f"a move was used: {out}"
    assert targets, "no Graveler showed: the case under test was not exercised"


def test_grind_trains_the_named_pokemon_through_its_evolution(live):
    """A level-5 Caterpie at the back of a level-70 team: grind(pokemon=…) leads it on grass its own size until it evolves at 7, and puts the team's lead back."""
    _stage(live, ((3, 0), 6, 8))
    last = len(live.r.read_party()) - 1
    live.patch_mon(last, species=10, level=5, exp=exp_for_level(GROWTH_RATE.get(10, 0), 5), moves=[33, 0, 0, 0], pps=[35, 0, 0, 0])
    pid = live.r.read_party()[last].personality
    out = ""
    for _ in range(40):
        live.heal_hp()
        out = _call(live, "grind", pokemon="caterpie", level=7, auto_battles=20)
        if live.r.detect_context() == GameContext.IN_BATTLE:
            assert sweep_stage.win_battle(live), out
        _call(live, "advance_dialog")
        if next(p for p in live.r.read_party() if p.personality == pid).level >= 7:
            break
    trainee = next(p for p in live.r.read_party() if p.personality == pid)
    assert trainee.level >= 7 and trainee.species_id == 11, (trainee.species_name, trainee.level, out)


def test_a_hunt_fishes_in_the_safari_zone(live):
    """Dratini only bites in the Safari Zone: the hunt pays the fee, walks to water, casts, and hands each Safari battle to the model."""
    _stage(live, ((3, 0), 6, 8))
    live.give_key_item(264)                                                  # Super Rod
    out = ""
    for _ in range(60):
        out = _call(live, "quest", name="hunt dratini")
        if live.r.detect_context() == GameContext.IN_BATTLE:
            live.c._battle_settle(40)
            if live.r.read_enemy_lead().species_id == 147:
                break
            _call(live, "safari", action="run")
            _call(live, "advance_dialog")
    assert live.r.detect_context() == GameContext.IN_BATTLE and "★" in out and "Dratini" in out, (out, live.r.read_current_map())


def test_smashed_rocks_come_back_when_the_hunt_re_enters(live):
    _stage(live, ((1, 72),))                                                 # Cerulean Cave 1F
    live.repel()                                                             # this is about the rocks, not what hides under them
    rocks = [(x, y) for _l, gfx, x, y, _f in live.r.read_object_templates() if gfx == Addr.OBJ_GFX_ROCK_SMASH]
    broken = next(r for r in rocks if live.c._smash_rock(r))
    flag = next(f for _l, _g, x, y, f in live.r.read_object_templates() if (x, y) == broken)
    assert live.r.read_flag(flag)                                            # removeobject set the rock's hide flag
    assert live.c._hunt_reenter((1, 72))
    assert tuple(live.r.read_current_map()) == (1, 72) and not live.r.read_flag(flag)
