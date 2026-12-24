"""The post-game eval start (tools/make_post_game_fixture.py → saves/live/post_hof_played.ss1) and what a smoke run from the old start turned up: the encounter
hand-off naming the last battle's foe, and the shop picking a Mart behind a gate."""
import json

import pytest

from game.constants import Addr
from game.state import GameContext


def test_the_post_game_eval_start_is_a_game_that_can_exist(live):
    live.load("post_hof_played")
    from tools.make_post_game_fixture import missing
    assert tuple(live.r.read_current_map()) == (3, 0) and live.r.read_badges()[0] == 8 and not missing(live.r)
    live.m.tick(600)                                         # at rest: a first build was saved mid-step through the front door and resumed indoors
    assert tuple(live.r.read_current_map()) == (3, 0) and live.r.detect_context() == GameContext.OVERWORLD
    assert "▶ sevii_one_island" in live.c._quest_tool("")
    from evals.scenarios import POST_GAME_START, by_name
    assert POST_GAME_START.endswith("post_hof_played.ss1")
    assert all(by_name(n).start_state == POST_GAME_START for n in ("post_game_national_dex", "achievements_post_game_points", "post_game_dex"))


def test_the_hand_off_names_the_pokemon_of_this_battle_not_the_last(live):
    """Wild encounters on Route 21's water, each ended by a KO: at the hand-off gBattleMons[1] still holds the fainted foe before (on foot the walker reaches the
    message later, when the slot is already filled)."""
    live.load("post_hof_played")
    live.c._fly_towns = lambda: {}                            # surf there: a flight meets nothing
    checked = 0
    for trip in range(36):
        out = live.c._execute("go_to", json.dumps({"destination": ("Cinnabar Island", "Pallet Town")[(trip // 6) % 2]}))
        if live.r.detect_context() != GameContext.IN_BATTLE:
            continue
        raw = live.m.read_range(Addr.ENEMY_PARTY, 100)
        truth = live.r._decode_mon(raw, 0)                   # gEnemyParty[0]: generated before the battle's first frame
        assert f"wild {truth.species_name} L{truth.level} (HP {truth.max_hp}/{truth.max_hp})" in out, out
        checked += 1
        live.c._auto_fight()
        if checked == 4:
            return
    raise AssertionError(f"only {checked} wild encounter(s) in 36 trips")


def test_shop_passes_over_a_mart_behind_a_gate(live):
    """No Tea yet, in Celadon: Saffron's is the nearest clerk with a Hyper Potion by hops, and its gate guards turn everyone back."""
    live.load("celadon_gym_door")
    assert not live.r.read_flag(0x2A6)
    assert "Tea" in live.c._closed_by_gate((14, 5)) and not live.c._closed_by_gate((10, 1))       # Saffron's Mart, the Dept. Store next door
    before = (tuple(live.r.read_current_map()), tuple(live.r.read_player_pos()))
    out = live.c._execute("shop", json.dumps({"item": "Hyper Potion"}))
    assert "can be reached yet" in out and "Tea" in out, out
    assert (tuple(live.r.read_current_map()), tuple(live.r.read_player_pos())) == before


def test_walking_out_of_a_door_returns_with_the_field_back(live):
    """walk_to returned mid-fade, so the next call could not fly: from the Indigo Plateau a shop() walked into Victory Road, and fly_to refused."""
    live.load("post_hof_played")
    live.c._execute("fly_to", json.dumps({"town": "Indigo Plateau"}))
    live.c._execute("go_to", json.dumps({"destination": "map:13,0"}))              # into the Plateau's Center
    assert tuple(live.r.read_current_map()) == (13, 0)
    out = live.c._execute("walk_to", json.dumps({"x": 11, "y": 16}))
    assert out.startswith("Exited through") and live.r.detect_context() == GameContext.OVERWORLD, out
    out = live.c._execute("fly_to", json.dumps({"town": "Celadon"}))
    assert tuple(live.r.read_current_map()) == (3, 6), out


def test_the_route_4_tutor_is_reached_out_of_mt_moon(live):
    """The two move tutors on Route 4 stand in a pocket entered only from Mt. Moon's east exit; "Route 4" landed on the Cerulean side and every try failed."""
    live.load("post_hof_played")
    wigglytuff = next(i for i, p in enumerate(live.r.read_party()) if p.species_name == "Wigglytuff")
    out = ""
    for _ in range(30):
        out = live.c._execute("tutor", json.dumps({"move": "Mega Kick", "pokemon": "Wigglytuff", "forget": "Double Slap"}))
        if "Mega Kick" in live.r.read_party()[wigglytuff].move_names:
            assert "learned Mega Kick" in out, out
            for _ in range(8):                                  # success means the talk is over: his closing line used to be left open, and closing it talked to him again
                assert live.r.detect_context() == GameContext.OVERWORLD, out
                live.m.tick(10)
            return
        if live.r.detect_context() == GameContext.IN_BATTLE:
            live.c._auto_fight()
        assert "Couldn't walk up" not in out and "Can't reach" not in out, out
    raise AssertionError(out)


@pytest.mark.parametrize("move, mon, forget", [("Psychic", "Wigglytuff", "Pound"), ("Return", "Raichu", "Slam")])
def test_a_free_tm_is_fetched_and_taught_by_one_tutor_call(live, move, mon, forget):
    """The move-upgrade note points at two NPCs' free TMs; neither house had a go_to name or any tool that could collect them."""
    live.load("post_hof_played")

    def knows() -> bool:
        return any(move in p.move_names for p in live.r.read_party() if p.species_name == mon)
    out = ""
    for _ in range(12):
        out = live.c._execute("tutor", json.dumps({"move": move, "pokemon": mon, "forget": forget}))
        if knows():
            return
        if live.r.detect_context().name == "IN_BATTLE":
            live.c._auto_fight()
    raise AssertionError(out)


@pytest.mark.parametrize("move, mon, forget", [("Counter", "Raichu", "Slam"), ("Double-Edge", "Raichu", "Slam")])
def test_a_tutor_behind_a_counter_or_with_a_hyphen_teaches_and_says_so(live, move, mon, forget):
    """The Counter tutor sits behind a counter ("couldn't walk up"); "Double Edge" in the table was never matched against the game's "Double-Edge", so a taught lesson was reported as failed."""
    live.load("post_hof_played")
    out = ""
    for _ in range(40):
        out = live.c._execute("tutor", json.dumps({"move": move, "pokemon": mon, "forget": forget}))
        if any(move in p.move_names for p in live.r.read_party() if p.species_name == mon):
            break
        if live.r.detect_context().name == "IN_BATTLE":
            live.c._auto_fight()
            live.c._advance_to_control(tries=10)
        assert "Couldn't walk up" not in out and "Can't reach" not in out, out
    assert f"learned {move}" in out, out
