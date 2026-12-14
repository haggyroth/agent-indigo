"""The post-game eval start (tools/make_post_game_fixture.py → saves/live/post_hof_played.ss1) and what a smoke run from the old start turned up: the encounter
hand-off naming the last battle's foe, and the shop picking a Mart behind a gate."""
import json

from game.constants import Addr
from game.state import GameContext


def test_the_post_game_eval_start_is_a_game_that_can_exist(live):
    live.load("post_hof_played")
    from tools.make_post_game_fixture import missing
    assert tuple(live.r.read_current_map()) == (3, 0) and live.r.read_badges()[0] == 8 and not missing(live.r)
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
