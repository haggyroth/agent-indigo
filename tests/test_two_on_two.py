"""A double battle in the memory reader (no emulator): whose choice it is, which foe an attack meets, and who has just gone down."""
from types import SimpleNamespace as NS

import pytest

from agent.observation import _two_on_two
from game.constants import Addr
from game.memory_reader import LeafGreenReader, sides
from game.menu import forced_party_screen

MON, SIZE = Addr.BATTLE_MON0_SPECIES, Addr.BATTLE_MON_SIZE
IDLE, FIGHT = 0x0802E3B5, Addr.CTRL_CHOOSE_ACTION_ALT


class Mem:
    """gBattleMons for four battlers: `hp` (None = nobody was ever there)."""
    def __init__(self, hp=(50, 40, 30, 20), double=True, menu=0, absent=0, cb2=Addr.CB2_BATTLE, selecting=True):
        self.hp, self.absent, self.menu, self.cb2 = list(hp), absent, menu, cb2
        self.flags = Addr.BATTLE_TYPE_TRAINER | (Addr.BATTLE_TYPE_DOUBLE if double else 0)
        self.main = Addr.BATTLE_MAIN_ACTION_SELECT if selecting else 0x08012345

    def read8(self, a):
        return {Addr.ABSENT_BATTLERS: self.absent, Addr.BATTLE_OUTCOME: 0}.get(a, 25 if MON <= a < MON + 4 * SIZE and (a - MON) % SIZE == 0x2A else 0)

    def read16(self, a):
        if not MON <= a < MON + 4 * SIZE or self.hp[(a - MON) // SIZE] is None:
            return 0
        b, off = divmod(a - MON, SIZE)
        return {0: (3, 35, 17, 39)[b], 0x28: self.hp[b], 0x2C: 60}.get(off, 0)

    def read32(self, a):
        if (a - Addr.BATTLE_CTRL_FUNC) in (0, 4, 8, 12):
            return FIGHT if (a - Addr.BATTLE_CTRL_FUNC) // 4 == self.menu else IDLE
        return {Addr.BATTLE_TYPE_FLAGS: self.flags, Addr.BATTLE_MAIN_FUNC: self.main, Addr.GMAIN_CALLBACK2: self.cb2}.get(a, 0)


def reader(**kw):
    return LeafGreenReader(Mem(**kw))


def test_a_single_battle_is_always_ours_0_against_1():
    assert sides(reader(double=False, menu=2, hp=(0, 0, 30, 20))) == (0, 1)
    assert sides(NS()) == (0, 1)                                                # a reader that knows nothing of it


@pytest.mark.parametrize("menu", [0, 2])
def test_the_one_whose_menu_is_up_is_the_one_choosing(menu):
    r = reader(menu=menu)
    assert r.our_battler() == menu and r.battler_choosing(menu) and not r.battler_choosing(2 - menu)
    assert r.read_active_battle_species() == (3 if menu == 0 else 17) and r.read_active_battle_hp() == (50 if menu == 0 else 30)


def test_a_menu_left_over_while_the_turn_plays_is_no_choice():
    assert not reader(selecting=False).battler_choosing(0)


def test_the_choice_stays_with_the_one_who_opened_the_bag():
    r = reader(menu=2)
    assert r.our_battler() == 2
    r.client.menu, r.client.cb2 = None, Addr.CB2_PARTY_MENU                       # its party screen is up, nobody is down
    assert r.our_battler() == 2


def test_with_one_of_ours_gone_the_other_one_fights_on():
    assert reader(hp=(0, 40, 30, 20), menu=2, absent=0b1).our_battler() == 2
    assert reader(hp=(50, 40, 0, 20), menu=0, absent=0b100).our_battler() == 0


def test_an_attack_goes_for_the_left_foe_until_it_is_down():
    assert reader().foe_battler() == 1
    assert reader(hp=(50, 0, 30, 20), absent=0b10).foe_battler() == 3
    assert reader(hp=(50, 0, 30, 0)).foe_battler() == 1                          # both down: the battle is over, not a third foe


def test_who_is_down_leaves_out_a_place_that_stays_empty():
    assert reader(hp=(50, 0, 30, 20)).battlers_down() == [1]
    assert reader(hp=(50, 0, 0, 20), absent=0b10).battlers_down() == [2] and reader(hp=(50, 0, 0, 20)).battlers_down(1) == [1]


def test_a_replacement_is_asked_for_the_one_that_fell_and_not_for_an_empty_place():
    fell = reader(hp=(50, 40, 0, 20), menu=None, cb2=Addr.CB2_PARTY_MENU)
    assert forced_party_screen(fell.client, fell) and fell.our_battler() == 2
    empty = reader(hp=(50, 40, 0, 20), menu=0, cb2=Addr.CB2_PARTY_MENU, absent=0b100)       # nobody was left to send there: this is an ordinary party screen
    assert not forced_party_screen(empty.client, empty)


def test_the_model_is_told_who_it_chooses_for_and_about_all_four():
    r = reader()
    line = _two_on_two(r, *sides(r))[0]
    assert "choose for Venusaur" in line and "Pidgeotto" in line and "Clefairy" in line and "Jigglypuff" in line and "goes for Clefairy while it stands" in line
    r = reader(hp=(0, 0, 30, 20), menu=2, absent=0b11)
    line = _two_on_two(r, *sides(r))[0]
    assert "choose for Pidgeotto" in line and "it fights alone" in line and "Clefairy" not in line and "Venusaur" not in line
    assert _two_on_two(reader(double=False), 0, 1) == []
