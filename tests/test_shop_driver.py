"""The Mart buy driver against a simulated buy list (#press-waste audit 2026-11-29): the list scrolls in a 4-row window, the quantity box takes Up (+1) and Right (+10), then "…Okay?" and the
"Here you go!" message each want a key. No emulator."""
import pytest

pytest.importorskip("openai")

from agent.lm_studio_client import AgentClient   # noqa: E402
from game.constants import Addr                   # noqa: E402

SD = Addr.SHOP_DATA
ITEMS = [4, 22, 13, 14, 18, 17, 15, 85, 86]       # Poké Ball, Super Potion, Potion, Antidote, Paralyze Heal, Awakening, Burn Heal, Escape Rope, Repel


class FakeShop:
    """Doubles as mgba + reader. mode: list | qty | confirm | msg | exit."""
    def __init__(self, money=100000, unit=100):
        self.items, self.money, self.unit = list(ITEMS), money, unit
        self.n = len(self.items) + 1                       # + CANCEL
        self.scroll, self.row, self.mode = 0, 0, "list"
        self.count, self.maxq, self.yes, self.item = 1, 0, True, None
        self.bag = {}
        self.taps = []

    # --- memory the driver reads
    def read16(self, addr):
        return {SD + Addr.SHOP_SCROLL: self.scroll, SD + Addr.SHOP_SELROW: self.row, SD + Addr.SHOP_MAXQTY: self.maxq if self.mode != "list" else self.maxq}.get(addr, 0)

    def read32(self, addr):
        if addr == SD + Addr.SHOP_ITEMPRICE:
            return self.unit * self.count if self.mode in ("qty", "confirm", "msg") else self.unit
        return 0

    def count_item(self, iid):
        return self.bag.get(iid, 0)

    def tick(self, *a):
        pass

    # --- the menu
    @property
    def pos(self):
        return self.scroll + self.row

    def tap(self, b):
        self.taps.append(b)
        getattr(self, f"_{self.mode}", lambda b: None)(b)

    def _list(self, b):
        if b == "Down" and self.pos < self.n - 1:
            if self.row < 3:
                self.row += 1
            else:
                self.scroll += 1                           # the bottom visible row: the LIST scrolls, selectedRow stays
        elif b == "Up" and self.pos > 0:
            if self.row > 0:
                self.row -= 1
            else:
                self.scroll -= 1
        elif b == "A" and self.pos < len(self.items):
            self.item, self.count, self.mode = self.items[self.pos], 1, "qty"
            self.maxq = min(99, self.money // self.unit)
        elif b == "B":
            self.mode = "exit"

    def _qty(self, b):
        if b == "Up":
            self.count = 1 if self.count + 1 > self.maxq else self.count + 1
        elif b == "Down":
            self.count = self.maxq if self.count - 1 <= 0 else self.count - 1
        elif b == "Right":
            self.count = min(self.maxq, self.count + 10)
        elif b == "Left":
            self.count = max(1, self.count - 10)
        elif b == "A":
            self.mode, self.yes = "confirm", True
        elif b == "B":
            self.mode = "list"

    def _confirm(self, b):
        if b == "Down":
            self.yes = False
        elif b == "Up":
            self.yes = True
        elif b == "A":
            if self.yes:
                self.bag[self.item] = self.bag.get(self.item, 0) + self.count
                self.money -= self.count * self.unit
                self.mode = "msg"
            else:
                self.mode = "list"
        elif b == "B":
            self.mode = "list"

    def _msg(self, b):
        if b in ("A", "B"):
            self.mode = "list"


def _client(shop):
    c = AgentClient.__new__(AgentClient)
    c.mgba = shop
    c.reader = shop
    c._shop_item_list = lambda: shop.items
    c._wait_idle = lambda *a, **k: None
    return c


def test_every_item_down_a_scrolling_list_is_bought_and_the_list_is_left_alone():
    """The watched bug: after the Antidote (row 3 of the window) the liveness probe's Down SCROLLED the list and left selectedRow alone, read as 'dead', and the caller pressed A on the live list —
    selecting items, opening quantity boxes, ending on 'ESCAPE ROPE, and you want 6? Okay?' with three items skipped."""
    shop = FakeShop()
    c = _client(shop)
    for iid, qty in ((4, 5), (22, 5), (14, 2), (18, 2), (17, 1), (15, 1)):
        assert c._buy_one_item(iid, qty, shop.unit) == qty, (iid, shop.bag, shop.mode)
        assert shop.mode == "list", (iid, shop.mode)
    assert shop.bag == {4: 5, 22: 5, 14: 2, 18: 2, 17: 1, 15: 1}                      # nothing else was selected or bought (no Escape Rope)
    assert 85 not in shop.bag


def test_the_probe_reads_the_absolute_row():
    shop = FakeShop()
    c = _client(shop)
    shop.scroll, shop.row = 2, 3                                                       # on the bottom visible row, with entries below
    assert c._buy_list_interactive() is True
    assert shop.pos == 5                                                               # and the probe put the highlight back on the same entry (the window may have shifted)
    shop.mode = "msg"
    assert c._buy_list_interactive() is False                                          # text on screen: inert


def test_a_quantity_is_dialed_in_tens_and_ones():
    shop = FakeShop()
    c = _client(shop)
    assert c._buy_one_item(4, 23, shop.unit) == 23
    qty_keys = [b for b in shop.taps if b in ("Up", "Right")]
    assert qty_keys.count("Right") == 2 and qty_keys.count("Up") >= 2 and len(shop.taps) < 14, shop.taps     # it was 22 Ups for 23 balls


def test_a_list_that_stops_taking_input_is_abandoned_after_three_dead_presses():
    shop = FakeShop()
    shop.mode = "confirm"                                                              # a "…Okay?" prompt is up: Down/Up move ITS cursor, not the list's
    c = _client(shop)
    assert c._buy_one_item(14, 2, shop.unit) == -1
    assert len(shop.taps) <= 5, shop.taps                                              # it was 40 dead presses per item (120 for three)


def test_a_visit_that_buys_nothing_says_why_and_what_the_counter_sells():
    """A watched run at the Indigo Plateau (no Hyper Potion there) took the old one-size message to mean the building had no shop."""
    c = AgentClient.__new__(AgentClient)
    out = c._shop_nothing((13, 0), 2044, [{"item_id": 21, "qty": 1}, {"item_id": 20, "qty": 1}], {2, 20, 24, 84})
    assert "bought nothing" in out and "Indigo Plateau" in out and "Hyper Potion isn't sold here" in out and "Max Potion costs ¥2500" in out
    assert "You have ¥2044" in out and "Revive ¥1500" in out and "Max Repel ¥700" in out and "shop(item=" in out
