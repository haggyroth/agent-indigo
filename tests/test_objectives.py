"""The completionist run (no emulator): the one objective list — open here, losable, lost — and the order rule "a Gym's trainers before its Leader"."""
from types import SimpleNamespace

import pytest

from game.state import GameContext
from knowledge import objectives as ob
from knowledge import sevii, sweeps
from knowledge.area_sweeps import AREAS
from knowledge.run_modes import COMPLETIONIST, HALL_OF_FAME, completionist_text

CERULEAN, CERULEAN_GYM, MT_MOON_1F, ROUTE_3 = (3, 3), (7, 5), (1, 1), (3, 21)


def game(flags=(), var=None, badges=0, owned=(), here=(3, 0), fought=(), achievements=None, quests=()):
    flags = set(flags)
    return ob.Game(flag=lambda n: n in flags, var=lambda n: (var or {}).get(n, 0), badges=badges, owned=frozenset(owned), here=here, fought=frozenset(fought),
                   achievements=achievements or {}, quests=tuple(quests))


def by_name(objs, name):
    return next((o for o in objs if o.name == name), None)


def test_an_area_is_open_here_until_it_is_finished():
    d = AREAS["Mt. Moon"]
    o = by_name(ob.objectives(game(here=MT_MOON_1F, flags=d["items"][:1])), "Mt. Moon")
    assert o.here and o.left == f"{len(d['trainers'])} trainers, {len(d['items']) - 1} items" and o.call == "quest('sweep Mt. Moon')"
    assert by_name(ob.objectives(game(here=MT_MOON_1F, flags=d["trainers"] + d["items"])), "Mt. Moon") is None


def test_a_gym_is_here_in_its_town_and_lost_by_beating_the_leader():
    flags = AREAS["Cerulean Gym"]["trainers"]
    for here in (CERULEAN, CERULEAN_GYM):
        o = by_name(ob.objectives(game(here=here)), "Cerulean Gym")
        assert o.here and o.loses == "you beat Misty" and not o.lost
    # the Leader's script sets every trainer flag: they were not fought, so they are reported lost, not done
    o = by_name(ob.objectives(game(flags=flags, badges=0b11, here=CERULEAN_GYM)), "Cerulean Gym")
    assert o.lost and not o.here and o.left == "2 trainers" and o.call == ""
    assert by_name(ob.objectives(game(flags=flags, badges=0b11, fought=flags)), "Cerulean Gym") is None


def test_the_ss_anne_is_lost_once_the_ship_has_sailed():
    assert by_name(ob.objectives(game()), "S.S. Anne").loses.startswith("you leave the ship")
    o = by_name(ob.objectives(game(var={ob.VAR_VERMILION_SCENE: ob.SHIP_SAILED})), "S.S. Anne")
    assert o.lost and not o.call


def test_rockets_that_go_home_are_lost_but_the_rest_of_their_area_is_not():
    d = AREAS["Mt. Moon"]
    hide, _name, members = d["vanish"][0]
    before = by_name(ob.objectives(game()), "Mt. Moon")
    assert "Giovanni in the Viridian Gym" in before.loses and not before.lost
    after = by_name(ob.objectives(game(flags=[hide])), "Mt. Moon")
    assert not after.lost and after.left == f"{len(d['trainers']) - len(members)} trainers, {len(d['items'])} items"
    others = [f for f in d["trainers"] if f not in members]
    gone = by_name(ob.objectives(game(flags=[hide, *others, *d["items"]])), "Mt. Moon")
    assert gone.lost and gone.left == f"{len(members)} trainers"


def test_the_one_time_fights_and_statics_are_losable_then_lost():
    names = {aid: ob._MISSABLE_TITLES[aid] for aid in (34777, 34806, 541932)}
    objs = ob.objectives(game())
    assert all(by_name(objs, n) and not by_name(objs, n).lost for n in names.values())
    objs = ob.objectives(game(var={ob.VAR_ROUTE22_SCENE: 2}, flags=[0x2BE, *ob.SNORLAX_GONE]))
    assert all(by_name(objs, n).lost for n in names.values())
    # done is done: a caught Articuno or a ticked achievement leaves the list
    objs = ob.objectives(game(flags=[0x2BE], owned=[144], achievements={34806: "yes"}))
    assert by_name(objs, names[34806]) is None


def test_every_missable_area_achievement_is_an_area_of_the_list():
    for aid, title in ob._MISSABLE_TITLES.items():
        covered = aid in ob._AREA_ACHIEVEMENT.values() or aid in [a for a, _e, _f in ob._EVENT_LOSSES]
        assert covered or aid in (34808, 34809, 541985), title                  # the roaming beast, the 171 dex and the Fame Checker have no single event the flags tell


def test_uncaught_wild_species_here_and_open_quests():
    g = game(here=ROUTE_3, owned=[16], quests=[("magikarp", "Magikarp", "Route 4 Pokémon Center"), ("dig", "TM28", "Cerulean City, behind the house")])
    objs = ob.objectives(g)
    catch = next(o for o in objs if o.kind == "catch")
    assert "Spearow" in catch.left and "Pidgey" not in catch.left and catch.here
    assert not by_name(objs, "magikarp").here and next(o for o in ob.objectives(g._replace(here=CERULEAN)) if o.name == "dig").here


def test_the_listing_groups_here_losable_and_lost():
    objs = ob.objectives(game(here=CERULEAN, flags=AREAS["Vermilion Gym"]["trainers"], badges=0b100))
    text = ob.listing(objs)
    here, rest = text.split("CAN BE LOST")
    assert "Cerulean Gym: 2 trainers" in here and "gone once you beat Misty" in here
    assert "Celadon Gym" in rest.split("ALREADY LOST")[0] and "OPEN ELSEWHERE" in rest
    assert "Vermilion Gym: 3 trainers" in text.split("ALREADY LOST")[1]
    assert "Viridian Forest" not in text and "Viridian Forest" in ob.listing(objs, show_all=True)


def test_the_observation_line_says_what_is_here_and_what_would_be_lost():
    line = ob.here_line(ob.objectives(game(here=CERULEAN_GYM)))
    assert line.startswith("TO DO HERE (optional, your call): Cerulean Gym 2 trainers — GONE once you beat Misty")
    everything = [f for a in AREAS.values() for f in a["trainers"] + a["items"]]
    assert ob.here_line(ob.objectives(game(flags=everything, owned=range(1, 152)))) == ""


def test_islands_the_ferry_does_not_reach_yet_are_not_offered():
    """A watched run read Five and Six Island off the list with only the Tri-Pass and took all the islands for open."""
    tri_pass = game(var={sevii.VAR_ONE_ISLAND: 1})
    objs = ob.objectives(tri_pass)
    five, three = by_name(objs, "Five Island region"), by_name(objs, "Two-Three Island (Cape Brink, Bond Bridge, Berry Forest)")
    assert "Rainbow Pass" in five.needs and five.call == ""
    assert three.needs == "" and three.call.startswith("quest('sweep")
    text = ob.listing(objs)
    assert "quest('sweep Five Island region')" not in text and "NOT REACHABLE YET" in text and "Five Island region" in text.split("NOT REACHABLE YET")[1]
    rainbow = ob.objectives(game(var={sevii.VAR_ONE_ISLAND: 5}))
    assert by_name(rainbow, "Five Island region").needs == "" and "NOT REACHABLE" not in ob.listing(rainbow)
    before = by_name(ob.objectives(game()), "Kindle Road / Mt. Ember")
    assert "sevii_one_island" in before.needs


# ── the harness side ─────────────────────────────────────────────────────────────────────────────

pytest.importorskip("openai")
from agent.lm_studio_client import AgentClient  # noqa: E402


def _client(mode=COMPLETIONIST, badges=0, sweep=None, hp=1.0, context=GameContext.OVERWORLD):
    c = AgentClient.__new__(AgentClient)
    flags, state = set(), {"context": context}
    c.run_mode = mode
    c.reader = SimpleNamespace(read_flag=lambda n: n in flags, read_badges=lambda: (0, badges), detect_context=lambda: state["context"],
                               read_party=lambda: [SimpleNamespace(max_hp=30, hp_percent=hp)])
    c.poll_state = lambda: None
    c.swept = []

    def _sweep(area):
        c.swept.append(area)
        return sweep(flags, state) if sweep else "nothing"
    c._sweep = _sweep
    return c


def _battle(flags, state):
    state["context"] = GameContext.IN_BATTLE
    return "A battle started"


def _cleared(flags, _state):
    flags.update(sweeps.GYM_TRAINER_FLAGS[1])
    return "done"


def test_the_gym_trainers_are_fought_before_the_leader():
    c = _client(sweep=_battle)
    out = c._gym_trainers_first(CERULEAN_GYM)
    assert c.swept == ["Cerulean Gym"] and "beating Misty marks them all beaten" in out and "challenge_leader() again" in out
    assert _client(sweep=_cleared)._gym_trainers_first(CERULEAN_GYM) == ""          # all fought: on to the Leader


def test_unreachable_trainers_are_said_once_and_the_leader_is_never_walled():
    c = _client()
    assert "were not reached" in c._gym_trainers_first(CERULEAN_GYM)
    assert c._gym_trainers_first(CERULEAN_GYM) == "" and c.swept == ["Cerulean Gym"]


def test_a_hurt_lead_heals_first_and_is_not_counted_as_unreachable():
    c = _client(hp=0.2, sweep=lambda f, s: "Skipped / note: heal() before the next trainer.")
    assert "heal()" in c._gym_trainers_first(CERULEAN_GYM)
    assert c._gym_order_told is None


@pytest.mark.parametrize("kwargs", [{"mode": HALL_OF_FAME}, {"badges": 0b10}, {"context": GameContext.DIALOG_OPEN}])
def test_the_order_rule_stays_out_of_the_way(kwargs):
    c = _client(**kwargs)
    assert c._gym_trainers_first(CERULEAN_GYM) == "" and c.swept == []


def test_the_system_prompt_carries_the_completionist_block_only_in_that_mode(tmp_path):
    from knowledge.system_prompt import build_system_prompt
    from memory.battle_journal import BattleJournal
    from memory.long_term import LongTermMemory
    ltm, journal = LongTermMemory(tmp_path / "p.json"), BattleJournal(tmp_path / "j.jsonl")
    assert "quest('todo')" in build_system_prompt(ltm, journal, completionist=completionist_text())
    assert "COMPLETIONIST RUN" not in build_system_prompt(ltm, journal)
