"""The observation says how the player is travelling (no emulator)."""
from types import SimpleNamespace as NS

import pytest

pytest.importorskip("openai")
from agent.observation import _header  # noqa: E402
from game.state import GameContext  # noqa: E402


def tick(biking=False, surfing=False, road=False, ctx=GameContext.OVERWORLD):
    reader = NS(is_biking=lambda: biking, is_surfing=lambda: surfing, read_flag=lambda f: road and f == 0x830)
    return NS(state=NS(context=ctx, player_x=3, player_y=4), ltm=NS(data={"badges_earned": 5}), in_battle=False, reader=reader, run=NS(prev_state=None),
              overworld=ctx == GameContext.OVERWORLD)


def lines(**kw):
    return " | ".join(_header(tick(**kw)))


def test_riding_the_bicycle_is_reported():
    assert "riding the Bicycle" in lines(biking=True) and "use_item('Bicycle')" in lines(biking=True)


def test_the_cycling_road_says_you_cannot_get_off_and_it_runs_south():
    out = lines(biking=True, road=True)
    assert "Cycling Road keeps you on it" in out and "south" in out


def test_surfing_is_reported_and_plain_walking_adds_nothing():
    assert "surfing" in lines(surfing=True)
    assert "Travelling" not in lines()


def test_nothing_is_added_off_the_field():
    assert "Travelling" not in lines(biking=True, ctx=GameContext.TRANSITIONING)


def test_a_map_change_is_not_told_as_steps():
    """Each map counts its tiles from its own corner: "moved (+41,-7)" after a door said nothing true."""
    def moved(prev_map, now_map, prev_pos=(3, 4)):
        t = tick()
        t.state.map_bank, t.state.map_id = now_map
        t.run.prev_state = NS(player_x=prev_pos[0], player_y=prev_pos[1], map_bank=prev_map[0], map_id=prev_map[1])
        return next(line for line in _header(t) if line.startswith("Movement"))
    assert moved((3, 1), (5, 4)) == "Movement: changed maps (Viridian City → Viridian City Pokémon Center)"
    assert moved((3, 1), (3, 1), (1, 4)) == "Movement: moved (+2,+0)" and "none" in moved((3, 1), (3, 1))
