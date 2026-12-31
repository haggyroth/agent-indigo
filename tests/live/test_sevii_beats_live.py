"""The post-game story on the Sevii Islands, on the real game (#360): each beat that agent/skills/sevii.py drives, from a live fixture, to the flag the game sets when it is over.
Battles are staged won (live/sweep_stage.win_battle): what is tested is the way there — ferries, warps, ledges, ice, boulders and scripted scenes."""
import json

from game.constants import Addr
from game.state import GameContext
from live import sweep_stage

ONE_ISLAND_SCENE, CINNABAR_SCENE, THREE_ISLAND_SCENE = 0x4076, 0x4071, 0x407B


def _var(live, n: int, v: int) -> None:
    live.m.write16(live.m.read32(Addr.SAVEBLOCK1_PTR) + Addr.VARS_OFFSET + 2 * (n - 0x4000), v)


def _outdoors(live) -> None:
    _var(live, 0x407E, 3)                                              # VAR_MAP_SCENE_VERMILION_CITY: a Seagallop is at the pier, as on any save past the S.S. Anne
    live.warp_to((3, 0), 6, 8)


def _rainbow_pass(live) -> None:
    """A post-story team in Pallet Town with all seven islands open."""
    sweep_stage.post_story_team(live)
    _var(live, ONE_ISLAND_SCENE, 5)
    _var(live, CINNABAR_SCENE, 4)
    live.give_key_item(368)                                            # the Rainbow Pass
    _outdoors(live)


def _drive(live, name: str, calls: int = 60) -> str:
    """quest(name), winning the battles it hands back, until it answers with something else."""
    out = ""
    for _ in range(calls):
        live.repel()                                                   # a test about the way there is not decided by the encounter rate
        live.heal_hp()
        for i in range(len(live.r.read_party())):
            live.patch_mon(i, pps=[30] * 4)
        out = live.c._execute("quest", json.dumps({"name": name}))
        if live.r.detect_context() == GameContext.IN_BATTLE:
            assert sweep_stage.win_battle(live), out
            continue
        if "to continue" not in out:
            break
    return out


def test_sevii_one_island_then_berry_forest_from_a_beaten_blaine(live):
    live.load("blaine_won")
    for i, moves in enumerate(sweep_stage.TEAM_MOVES[: len(live.r.read_party())]):
        live.patch_mon(i, moves=list(moves), pps=[30] * 4)
    live.league_ready(60)

    out = _drive(live, "sevii_one_island")
    assert live.r.read_flag(0x2A1), out                                # Three Island's port: the detour is over, the PC works
    assert live.r.read_var(THREE_ISLAND_SCENE) == 4, out               # … and the bikers were fought: the port's flag alone is set on landing, before them
    assert "berry_forest" in out                                       # … and it says how to get home

    out = _drive(live, "berry_forest")
    assert live.r.read_flag(0x2A3), out                                # Lostelle rescued
    assert live.r.read_var(CINNABAR_SCENE) == 4 and tuple(live.r.read_current_map()) == (3, 8), out      # … and Bill sailed us back


def test_national_dex_then_sevii_ruby(live):
    sweep_stage.post_story_team(live)
    _var(live, ONE_ISLAND_SCENE, 3)                                    # home from the first trip
    _var(live, CINNABAR_SCENE, 4)
    live.set_flag(0x82C)                                               # FLAG_SYS_GAME_CLEAR: the Elite Four are beaten
    live.set_flag(0x89B)                                               # One Island visited
    live.set_flag(0x840, False)
    live.set_flag(0x2DD, False)
    live.set_flag(0x089, False)                                        # the grunts are back at the Ruby Path
    live.set_dex(65)
    _outdoors(live)

    out = _drive(live, "national_dex")
    assert live.r.read_flag(0x840), out

    out = _drive(live, "sevii_ruby")
    assert live.r.read_flag(0x2DD), out
    assert live.r.read_var(ONE_ISLAND_SCENE) == 5, out                 # delivered: the Rainbow Pass


def test_national_dex_says_what_is_missing(live):
    live.load("post_hof")
    live.set_dex(20)
    live.set_flag(0x89B, False)
    out = live.c._execute("quest", json.dumps({"name": "national_dex"}))
    assert "40 more species" in out and "One Island" in out


def test_icefall_cave_gets_hm07_and_climbs_to_lorelei(live):
    _rainbow_pass(live)
    live.set_flag(0x08E, False)
    live.set_flag(0x1F1, False)
    _var(live, 0x4080, 0)
    for i, mon in enumerate(live.r.read_party()):                      # nobody knows Waterfall yet: the staged team does, for the far islands' water
        if 127 in mon.move_ids:
            live.patch_mon(i, moves=[m if m != 127 else 33 for m in mon.move_ids], pps=[30] * 4)

    out = _drive(live, "icefall_cave")
    assert live.r.read_flag(0x1F1), out                                # HM07, through the ice
    assert "teach_move" in out                                         # teaching it is the model's choice

    lead = list(live.r.read_party()[0].move_ids)
    live.patch_mon(0, moves=[*lead[:3], 127], pps=[30] * 4)            # stage the taught move (no Water type in this team)
    out = _drive(live, "icefall_cave")
    assert live.r.read_flag(0x08E), out                                # up the waterfall to Lorelei


def test_sevii_sapphire_through_the_dotted_hole_and_the_warehouse(live):
    _rainbow_pass(live)
    live.set_flag(0x08E)                                               # Lorelei rescued: the scientist has left the door
    for flag in (0x2D8, 0x2D6, 0x2E3, 0x2DC, 0x088):
        live.set_flag(flag, False)
    _var(live, 0x4088, 0)

    out = _drive(live, "sevii_sapphire")
    assert live.r.read_flag(0x2DC), out


def test_network_machine_links_with_the_sapphire(live):
    _rainbow_pass(live)
    live.set_flag(0x2DC)
    live.set_flag(0x844, False)

    out = _drive(live, "network_machine")
    assert live.r.read_flag(0x844), out


def test_tanoby_ruins_the_seven_switches(live):
    _rainbow_pass(live)
    live.set_flag(0x849, False)

    out = _drive(live, "tanoby_ruins")
    assert live.r.read_flag(0x849), out
