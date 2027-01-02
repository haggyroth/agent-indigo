"""Pacing for wild encounters: a press in a new direction only turns the player, and an arrow mat fires on one direction only (run 20261231-185229 stood on Victory Road 2F through eight watchdog stops)."""
from types import SimpleNamespace

from agent.skills.overworld import OverworldMixin
from game.state import GameContext

_D = {"Left": (-1, 0), "Right": (1, 0), "Up": (0, -1), "Down": (0, 1)}


class Field:
    """A player who turns on the first press in a new direction and walks on the next."""

    def __init__(self, floor, pos, facing="Down", warps=None):
        self.floor, self.pos, self.facing, self.warps = set(floor), pos, facing, dict(warps or {})
        self.presses = []

    def tap(self, button):
        self.presses.append(button)
        if button != self.facing:
            self.facing = button
            return
        there = (self.pos[0] + _D[button][0], self.pos[1] + _D[button][1])
        if there in self.floor:
            self.pos = there


def _skills(field, heading):
    s = OverworldMixin.__new__(OverworldMixin)
    s.mgba = field
    s.reader = SimpleNamespace(read_player_pos=lambda: field.pos, read_current_map=lambda: (1, 40), detect_context=lambda: GameContext.OVERWORLD)
    s.tilemap = SimpleNamespace(warp_press=lambda x, y: field.warps.get((x, y)))
    s._can_run = lambda _map: False
    s._warp_tiles = lambda: set(field.warps)
    s._wander_dir = heading
    return s


def test_a_turn_only_press_is_not_a_wall():
    field = Field(floor=[(3, 1), (4, 1), (5, 1)], pos=(4, 1), facing="Up")
    _skills(field, "Left")._wander_step()
    assert field.pos == (3, 1)


def test_an_arrow_mat_for_another_direction_is_the_way_out_of_a_pocket():
    field = Field(floor=[(48, 12), (49, 12)], pos=(49, 12), warps={(48, 12): "Down"})
    _skills(field, "Right")._wander_step()
    assert field.pos == (48, 12)


def test_a_door_and_a_mat_for_the_same_direction_are_not_paced_onto():
    for press in (None, "Left"):
        field = Field(floor=[(1, 1), (2, 1)], pos=(2, 1), warps={(1, 1): press})
        _skills(field, "Left")._wander_step()
        assert field.pos == (2, 1)
        assert "Left" not in field.presses
