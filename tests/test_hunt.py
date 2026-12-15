"""quest('hunt <species>') and grind(pokemon=…): where to look, what stops it, and which party member is trained."""
from types import SimpleNamespace

import pytest

from game.state import GameContext
from knowledge import hunt
from knowledge.party import find_member, next_evolution_level

pytest.importorskip("openai")
from agent.lm_studio_client import AgentClient  # noqa: E402

NONE = {"surf": False, "smash": False, "rods": set()}


def _plan(sid, here=(3, 0), **caps):
    return hunt.plan(sid, here=here, side_of=lambda m: 0 if m[0] != 2 else 5, distance=lambda m: m[1], **{**NONE, **caps})


def test_names_resolve_loosely():
    assert hunt.species_by_name("pidgey") == 16 and hunt.species_by_name("Slugma") == 218
    assert hunt.species_by_name("nidoran♀") == 29 and hunt.species_by_name("nidoran m") == 32
    assert hunt.species_by_name("nido") is None and hunt.species_by_name("") is None
    assert hunt.species_by_name("mewtwo") is None                                         # not a wild-table species


def test_a_common_spot_beats_a_near_rare_one_and_the_current_map_beats_an_equal_one():
    spots, blocked = _plan(16)
    assert hunt.describe(spots[0]) == "Route 1 (grass L2-5, 50% of encounters)" and not blocked
    spots, _ = _plan(16, here=(3, 21))                                                    # standing on Route 3 (30%)
    assert (spots[0][0], spots[0][1]) == (3, 21)


def test_what_the_party_cannot_do_is_named_and_the_sailed_ship_is_left_out():
    spots, blocked = _plan(72)                                                            # Tentacool: water and rods only
    assert not spots
    line = hunt.blocked_line(blocked)
    assert "needs Surf and the Soul Badge" in line and "S.S. Anne" not in line
    spots, _ = _plan(72, surf=True)
    assert spots and {s[2] for s in spots} == {"surf"}


def test_each_rod_has_its_own_fish():
    spots, blocked = _plan(147, rods={"good rod"})                                        # Dratini is the Super Rod's alone
    assert not spots and all("Super Rod" in why for _s, why in blocked)
    assert {s[2] for s in _plan(147, rods={"super rod"})[0]} == {"super rod"}


def test_the_safari_zone_comes_after_a_free_spot():
    spots, _ = _plan(129, rods={"old rod"})                                               # Magikarp: everywhere, the Safari among them
    assert (spots[0][0], spots[0][1]) not in hunt.SAFARI
    assert (spots[-1][0], spots[-1][1]) in hunt.SAFARI or (spots[-1][0] == 2)


def test_unown_wait_for_the_tanoby_key():
    spot = next(s for s in hunt.HUNT_SPOTS[201])
    assert "Tanoby" in hunt.blocker(spot, **NONE, tanoby=False)
    assert hunt.blocker(spot, **NONE, tanoby=True) == ""


def test_here_line_lists_the_maps_wild_pokemon():
    assert hunt.here_line((3, 19)).startswith("Wild on this map: ")
    assert "Pidgey (grass 50%)" in hunt.here_line((3, 19))
    assert hunt.here_line((4, 0)) == ""


def _client(ctx=GameContext.OVERWORLD, party=()):
    c = AgentClient.__new__(AgentClient)
    c.reader = SimpleNamespace(detect_context=lambda: ctx, read_current_map=lambda: (3, 19), read_party=lambda: list(party))
    return c


def test_the_refusals():
    assert "Pidgey (grass 50%)" in _client()._hunt("")
    assert "No wild Pokémon called 'mewtwo'" in _client()._hunt("mewtwo")
    assert "finish it first" in _client(GameContext.IN_BATTLE)._hunt("pidgey")
    assert "open field" in _client(GameContext.IN_MENU)._hunt("pidgey")


def test_quest_hunt_and_quest_safari_go_their_own_ways():
    c = _client()
    c._hunt = lambda q: f"hunt:{q}"
    c._safari_hunt = lambda q: f"safari:{q}"
    assert c._quest_tool("hunt mr mime") == "hunt:mr mime" and c._quest_tool("safari chansey") == "safari:chansey"


def _mon(sid, name, level, pid, nickname=""):
    return SimpleNamespace(species_id=sid, species_name=name, level=level, personality=pid, nickname=nickname or name.upper())


PARTY = [_mon(3, "Venusaur", 40, 11), _mon(63, "Abra", 9, 22, "Spoon"), _mon(128, "Tauros", 20, 33)]


def test_a_member_is_found_by_slot_nickname_or_species():
    assert find_member(PARTY, "2") is PARTY[1] and find_member(PARTY, "spoon") is PARTY[1] and find_member(PARTY, "ABRA") is PARTY[1]
    assert find_member(PARTY, "4") is None and find_member(PARTY, "mew") is None


def test_the_next_evolution_level():
    assert next_evolution_level(63) == 16 and next_evolution_level(10) == 7
    assert next_evolution_level(128) is None and next_evolution_level(133) is None     # no evolution; stones only
    assert next_evolution_level(161) == 15                                             # Johto's: Sentret


def _trainer(party, run=None, nuzlocke=None):
    c = _client(party=party)
    c._grind_run, c.nuzlocke = run, nuzlocke
    return c


def test_grind_focus_defaults_to_the_evolution_level_and_refuses_clearly():
    assert _trainer(PARTY)._grind_focus("abra", 0, PARTY) == (PARTY[1], 16)
    assert _trainer(PARTY)._grind_focus("abra", 12, PARTY) == (PARTY[1], 12)
    assert "doesn't evolve by level" in _trainer(PARTY)._grind_focus("tauros", 0, PARTY)
    assert "in the party" in _trainer(PARTY)._grind_focus("mew", 0, PARTY)
    dead = SimpleNamespace(is_dead=lambda m: m.personality == 22)
    assert "dead under the Nuzlocke rules" in _trainer(PARTY, nuzlocke=dead)._grind_focus("abra", 0, PARTY)


def test_grind_focus_follows_the_pokemon_through_an_evolution():
    evolved = [PARTY[0], _mon(64, "Kadabra", 16, 22), PARTY[2]]
    run = {"query": "abra", "focus": 22, "target": 20}
    assert _trainer(evolved, run=run)._grind_focus("Abra", 0, evolved) == (evolved[1], 20)


def test_only_the_focused_pokemon_lags():
    c = _trainer(PARTY, run={"focus": 22, "target": 16, "floor": 16})
    assert c._lagging_mons(PARTY) == [(1, PARTY[1])]
    c._grind_run["target"] = 9
    assert c._lagging_mons(PARTY) == []
