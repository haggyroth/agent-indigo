"""Silph Co. before Sabrina: the Gym (and the Copycat's house) are gated on Silph Co. being cleared, the "next gym" advice skips Sabrina until then, and
quest('silph_co') trains on the building's floor trainers — off the rival's and Giovanni's trigger tiles — while the team is short of the bosses' bar (no emulator)."""
from types import SimpleNamespace as NS

import pytest

from knowledge import silph_route as route
from knowledge.area_sweeps import AREAS
from knowledge.gates import MAP_GATES
from knowledge.readiness import FLAG_SILPH_DONE, assess, next_gym_target

FIVE = ["Brock", "Misty", "Lt. Surge", "Erika", "Koga"]


def mon(level, hp=100):
    return NS(level=level, current_hp=hp, max_hp=100, nickname="", species_name="Mon", move_ids=[], moves=[], pp=[])


# ── the gates ───────────────────────────────────────────────────────────────────────────────────────
def test_saffron_gym_and_copycat_house_wait_for_silph_co():
    for m in ((14, 3), (14, 0)):
        (req,) = MAP_GATES[m]
        assert req.kind == "flag" and req.value == FLAG_SILPH_DONE == 0x3E and "quest('silph_co')" in req.hint


def test_next_gym_skips_sabrina_until_silph_co_is_cleared():
    assert next_gym_target(FIVE)[0] == "Sabrina"
    assert next_gym_target(FIVE, silph_done=False)[0] == "Blaine"
    assert next_gym_target(FIVE + ["Blaine"], silph_done=False) is None          # Sabrina and Giovanni both wait on Silph Co.
    assert next_gym_target(FIVE + ["Blaine"], silph_done=True)[0] == "Sabrina"
    assert next_gym_target(FIVE + ["Blaine", "Sabrina"], silph_done=False)[0] == "Giovanni"   # Sabrina beaten: Silph Co. is behind us whatever the flag says


def test_readiness_points_at_silph_co_not_sabrinas_door():
    party = [mon(39), mon(33), mon(30), mon(30)]
    text = " ".join(n.text for n in assess(party, 10, 10, 0, FIVE + ["Blaine"], silph_done=False))
    assert "Sabrina's gym is next, but a Rocket grunt blocks its door" in text and "quest('silph_co') first" in text
    assert "Sabrina's gym is next (ace" not in text
    text = " ".join(n.text for n in assess(party, 10, 10, 0, FIVE, silph_done=False))
    assert "Blaine's gym is next" in text and "Sabrina" not in text
    text = " ".join(n.text for n in assess(party, 10, 10, 0, FIVE + ["Blaine"], silph_done=True))
    assert "Sabrina's gym is next (ace" in text


# ── the planner keeps off the bosses' tiles ──────────────────────────────────────────────────────────
def test_plan_never_steps_on_an_avoided_tile():
    goal = {route.SILPH_7F: set(route.RIVAL_TILES[route.SILPH_7F])}
    assert route.plan(route.SILPH_1F, (8, 19), goal=route.reach(goal), has_key=True) is not None
    assert route.plan(route.SILPH_1F, (8, 19), goal=route.reach(goal), has_key=True, avoid=route.RIVAL_TILES) is None


# ── quest('silph_co'): train first ───────────────────────────────────────────────────────────────────
pytest.importorskip("openai")
from agent.lm_studio_client import AgentClient   # noqa: E402
from knowledge import story_beats as sb          # noqa: E402


def client(levels, beaten_flags=(), losses=0):
    c = AgentClient.__new__(AgentClient)
    flags = set(beaten_flags)
    c.reader = NS(read_party=lambda: [mon(lv) for lv in levels], read_flag=lambda f: f in flags, read_key_items=lambda: [], read_bag=lambda: {}, read_current_map=lambda: (3, 6))
    c.ltm = NS(data={"beat_losses": {"silph_co": losses}} if losses else {})
    c._story = lambda: {b.key: "next" for b in sb.BEATS}
    c._bag_or_none = lambda: None
    c._ready_warned.add("silph_co")
    return c


def test_a_short_team_trains_on_the_floors_instead_of_meeting_the_bosses():
    c = client([39, 33, 33, 30])
    calls = []
    c._get_silph_co = lambda auto, train="": (calls.append(train), "driver")[1]
    assert c._quest_tool("silph_co") == "driver"
    assert "L40 for the best" in calls[0] and "your best Pokémon is L39" in calls[0]


def test_a_whiteout_raises_the_bar_but_still_trains_rather_than_refusing():
    c = client([41, 36, 36, 36], losses=1)
    calls = []
    c._get_silph_co = lambda auto, train="": (calls.append(train), "driver")[1]
    assert c._quest_tool("silph_co") == "driver" and "L42 for the best" in calls[0]


def test_a_ready_team_goes_for_the_bosses():
    c = client([42, 38, 36, 36])
    calls = []
    c._get_silph_co = lambda auto, train="": (calls.append(train), "driver")[1]
    assert c._quest_tool("silph_co") == "driver" and calls == [""]


def test_with_every_floor_trainer_beaten_the_loss_wall_applies_again():
    every = [f for f, *_ in AREAS["Silph Co."]["trainer_pos"]]
    c = client([41, 30, 30, 30], beaten_flags=every, losses=1)
    c._get_silph_co = lambda auto, train="": pytest.fail("must not walk in")
    assert c._quest_tool("silph_co").startswith("Not ready for quest('silph_co')")


def test_training_goal_is_every_unbeaten_trainer_and_never_a_boss():
    c = client([30], beaten_flags={0x246})                   # has the Lapras: the rival's tiles are spent
    c.reader.read_key_items = lambda: [355]
    stage, goal = c._silph_goal(True, train=True)
    assert stage == "the floor trainers"
    want = {(tuple(m), x, y) for _f, m, x, y in AREAS["Silph Co."]["trainer_pos"]}
    for fl, x, y in want:
        assert goal[fl] >= {t for t, _b in route.beside((x, y))} - set()
    assert c._silph_boss_tiles() == route.GIOVANNI_TILES
    every = [f for f, *_ in AREAS["Silph Co."]["trainer_pos"]]
    assert c._silph_goal(True, train=True, skip=set(every)) == (None, None)


def test_a_completionist_is_told_once_that_the_building_empties_when_giovanni_falls():
    from agent.skills import silph
    from game.state import GameContext
    from knowledge.run_modes import COMPLETIONIST
    c = client([60], beaten_flags={silph.FLAG_LAPRAS, silph.FLAG_RESCUED_FUJI})
    c.reader.read_key_items, c.reader.detect_context = (lambda: [355]), (lambda: GameContext.OVERWORLD)
    c.reader.read_current_map, c.reader.read_player_pos = (lambda: route.SILPH_11F), (lambda: (5, 12))
    c._advance_to_control = lambda **k: None
    met = []
    c._set_story_boss_lead = lambda who: met.append(who)
    c._silph_open_flags = lambda: pytest.fail("on to Giovanni") if met else frozenset()
    c.run_mode = COMPLETIONIST
    out = c._silph_run()
    assert "Giovanni is next" in out and "30 of Silph Co.'s trainers" in out and "quest('sweep Silph Co.')" in out and not met
    with pytest.raises(pytest.fail.Exception):
        c._silph_run()                                       # the second call goes on to him
    assert met == ["giovanni_silph"]
