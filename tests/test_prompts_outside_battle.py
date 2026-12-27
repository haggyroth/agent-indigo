"""The menu check, the lifts' doors and the new-move question outside a battle, without the game."""
from types import SimpleNamespace

import pytest

from agent.skills.movelearn import MoveLearnMixin
from game.menu import MenuDriver
from game.state import GameContext
from knowledge.map_graph import HEAL_KINDS, LIFT_DOORS, nearest_of_kind, route_to, way_outside


class _Clerk:
    """A text that turns into a list after `opens` frames; its cursor moves on Down / Up and stops at the ends."""
    def __init__(self, opens, rows=3, context=GameContext.DIALOG_OPEN):
        self.frames, self.opens, self.rows, self.cursor, self.before = 0, opens, rows, 0, context

    def up(self):
        return self.frames >= self.opens

    def tap(self, key):
        if self.up():
            self.cursor = min(self.rows - 1, max(0, self.cursor + {"Down": 1, "Up": -1}.get(key, 0)))

    def tick(self, n=1):
        self.frames += n

    def read8(self, _addr):
        return self.cursor


@pytest.mark.parametrize("opens, live", [(0, True), (5, True), (10, True), (15, True), (99, False)])
def test_a_list_that_opens_between_the_two_presses_is_seen(opens, live):
    """opens=5, 10 and 15: after the Down. It was called "not live", and the caller's A then bought from it."""
    clerk = _Clerk(opens)
    menus = MenuDriver(clerk, SimpleNamespace(detect_context=lambda: GameContext.IN_MENU if clerk.up() else clerk.before))
    assert menus.choice_live() is live
    assert clerk.cursor == 0                                      # and the cursor is back where it was


@pytest.mark.parametrize("lift", LIFT_DOORS)
def test_every_lift_has_a_way_out_but_is_no_way_through(lift):
    door, floor = LIFT_DOORS[lift]
    assert nearest_of_kind(lift, HEAL_KINDS) and way_outside(lift)
    assert route_to(lift, floor) == [("warp", door, floor)]


def test_no_route_goes_through_a_lift():
    route = route_to((1, 57), (3, 10))                            # Silph Co. 11F to Saffron: by the stairs or pads, never "up the lift and out of its door on 1F"
    assert route and all(tuple(step[2][:2]) not in LIFT_DOORS for step in route)


def _mon(*moves, species="Charizard"):
    return SimpleNamespace(move_names=list(moves), species_name=species)


def test_a_move_outside_a_battle_follows_the_same_rule_as_in_one():
    pick = MoveLearnMixin._slot_to_forget
    assert pick(_mon("Scratch", "Growl", "Ember", "Slash"), 53) == 1                              # Flamethrower over Growl
    assert pick(_mon("Strength", "Razor Leaf", "Giga Drain", "Vine Whip", species="Venusaur"), 74) is None       # not Growth over an attack
    assert pick(None, 53) is None and pick(_mon("Scratch"), 53) is None
