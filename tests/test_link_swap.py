"""The Cable Club trade (`link.swap`) is driven by what each core's trade screen shows and CHECKED afterwards (#487).

The live suite's Kadabra → Alakazam test failed about one run in eight: the last A of the trade animation reached a core that was already back on the trade screen (the other core takes a step
longer), which opened a Pokémon's SUMMARY / TRADE menu on it; the next swap's fixed key script then started from there, committed one core to a trade nobody answered, and returned "done"
because both cores had left the trade screen and come back. Hardware-free: a small simulation of the trade screen's state machine (decomp src/trade.c) stands in for the two cores."""
import pytest

from game import link
from game.link import A, B, DOWN, RIGHT, UP

PTR = 0x02001000


class Mon:
    def __init__(self, pid, species="X", level=5):
        self.personality, self.species_name, self.level = pid, species, level


class Core:
    """One side of the trade screen. `cb2` is 'trade' | 'summary' | 'anim'; `callback` is the screen's own sub-state."""

    def __init__(self, party):
        self.party = party
        self.cb2, self.callback, self.cursor, self.menu = "trade", link.CB_MAIN_MENU, 0, 0
        self.anim_left = 0
        self.keys_seen_in_anim = 0

    # what the reader sees
    def read32(self, addr):
        if addr == 0x030030F4:
            return {"trade": link.CB2_TRADE_SCREEN, "summary": link.CB2_SUMMARY_SCREEN, "anim": 0x0804C729}[self.cb2]
        if addr == link.TRADE_MENU_PTR:
            return PTR
        return 0

    def read8(self, addr):
        return {PTR + link.TRADE_CALLBACK_OFFSET: self.callback, PTR + link.TRADE_CURSOR_OFFSET: self.cursor}.get(addr, 0)

    def read_party(self):
        return self.party

    # one key press (a JOY_NEW)
    def key(self, k, own, other):
        if self.cb2 == "anim":
            self.anim_left = max(0, self.anim_left - (1 if k == A else 0))
            return
        if self.cb2 == "summary":
            if k in (A, B):
                self.cb2, self.callback = "trade", link.CB_MAIN_MENU
            return
        if self.callback == link.CB_MAIN_MENU:
            if k in (UP, DOWN, link.LEFT, RIGHT):
                keys = (UP, DOWN, link.LEFT, RIGHT)
                active = {i for i in range(6) if i < own} | {6 + i for i in range(6) if i < other} | {link._CANCEL}
                dests = link._CURSOR_MOVES[self.cursor][keys.index(k)]
                self.cursor = next((d for d in dests if d in active), 0)
            elif k == A:
                if self.cursor < 6:
                    self.callback, self.menu = link.CB_SELECTED_MON, 0
                elif self.cursor < 12:
                    self.cb2, self.callback = "summary", link.CB_SHOW_MON_SUMMARY
        elif self.callback == link.CB_SELECTED_MON:
            if k == DOWN:
                self.menu = min(1, self.menu + 1)
            elif k == B:
                self.callback = link.CB_MAIN_MENU
            elif k == A:
                if self.menu == 0:
                    self.cb2, self.callback = "summary", link.CB_SHOW_MON_SUMMARY
                else:
                    self.callback = 5                                      # CB_READY_WAIT: our choice is made, waiting for the partner
        elif self.callback == link.CB_CONFIRM_TRADE_PROMPT and k == A:
            self.callback = link.CB_IDLE


class Pair:
    """Two cores, the trade between them, and the TwoCoreLink surface `swap` uses. `anim = (n0, n1)`: the A presses each core's trade animation needs (unequal: one core comes back first)."""

    def __init__(self, party0, party1, anim=(3, 4), fail_trades=0):
        self.cores = [Core(party0), Core(party1)]
        self.clients = self.cores
        self.readers = self.cores
        self.anim = anim
        self.fail_trades = fail_trades
        self.history = []
        self.strays = 0                                                    # an A that opened a menu on a core that was already back on the trade screen after the animation

    def counts(self):
        return [len(c.party) for c in self.cores]

    def _settle(self):
        a, b = self.cores
        if a.callback == 5 and b.callback == 5 and a.cb2 == b.cb2 == "trade":
            a.callback = b.callback = link.CB_CONFIRM_TRADE_PROMPT         # "Is this trade okay?" is drawn once BOTH have chosen
        if a.callback == link.CB_IDLE and b.callback == link.CB_IDLE and a.cb2 == b.cb2 == "trade":
            gives = self._gives
            if self.fail_trades:
                self.fail_trades -= 1                                      # the animation runs and both come back, but nothing was exchanged
            else:
                a.party[gives[0]], b.party[gives[1]] = b.party[gives[1]], a.party[gives[0]]
            for core, n in zip(self.cores, self.anim):
                core.cb2, core.callback, core.anim_left, core.cursor = "anim", link.CB_MAIN_MENU, n, 0
        for core in self.cores:
            if core.cb2 == "anim" and core.anim_left == 0:
                core.cb2, core.callback, core.cursor = "trade", link.CB_MAIN_MENU, 0

    def press(self, k0=0, k1=0, hold=6, rest=24, timeout_ms=0):
        self.history.append((k0, k1))
        counts = self.counts()
        for i, (core, k) in enumerate(zip(self.cores, (k0, k1))):
            if k:
                was_back = core.cb2 == "trade" and self.cores[1 - i].cb2 == "anim"
                core.key(k, counts[i], counts[1 - i])
                if was_back and k == A and core.callback == link.CB_SELECTED_MON:
                    self.strays += 1
        self._settle()

    def run(self, frames, timeout_ms=0):
        self._settle()

    _gives = (1, 1)


def make(anim=(3, 4), fail_trades=0):
    return Pair([Mon(1, "Bulbasaur"), Mon(2, "Kadabra")], [Mon(3, "Bulbasaur"), Mon(4, "Rattata")], anim, fail_trades)


@pytest.mark.parametrize("anim", [(3, 4), (4, 3), (3, 3), (1, 6)])
def test_a_swap_exchanges_the_two_pokemon_whichever_core_comes_back_first(anim):
    pair = make(anim)
    link.swap(pair, 1, 1)
    assert [m.personality for m in pair.cores[0].party] == [1, 4] and [m.personality for m in pair.cores[1].party] == [3, 2]
    assert pair.strays == 0                                                    # no key reached a core that was already back on the trade screen


def test_two_swaps_in_a_row_trade_the_pokemon_there_and_back():
    """The live failure: the second swap began with a menu open on one core. Core 1 comes back first here, as it did in the failing run."""
    pair = make(anim=(4, 3))
    link.swap(pair, 1, 1)
    link.swap(pair, 1, 1)
    assert [m.personality for m in pair.cores[0].party] == [1, 2] and [m.personality for m in pair.cores[1].party] == [3, 4]
    assert pair.strays == 0


def test_a_swap_starts_from_a_menu_left_open_by_a_stray_key():
    """Whatever an earlier press left open (the SUMMARY / TRADE menu, or a summary screen), the swap backs out to the main menu first."""
    pair = make()
    pair.cores[1].callback, pair.cores[1].menu = link.CB_SELECTED_MON, 0
    pair.cores[0].cb2, pair.cores[0].callback = "summary", link.CB_SHOW_MON_SUMMARY
    link.swap(pair, 1, 1)
    assert [m.personality for m in pair.cores[0].party] == [1, 4] and [m.personality for m in pair.cores[1].party] == [3, 2]


def test_a_swap_that_did_not_trade_is_tried_again():
    pair = make(fail_trades=1)
    link.swap(pair, 1, 1)
    assert [m.personality for m in pair.cores[0].party] == [1, 4]


def test_a_swap_that_never_trades_fails_with_what_it_saw_not_with_a_silent_success(tmp_path, monkeypatch):
    monkeypatch.setattr(link, "FAILURE_DIR", tmp_path)
    pair = make(fail_trades=99)
    for c in pair.cores:
        c.save_state_file = lambda path: None
        c.framebuffer_png = lambda: b""
    pair.maps = lambda: [(0, 1), (0, 1)]
    pair.frame_counters = lambda: [0, 0]
    pair.sio_modes = lambda: [2, 2]
    with pytest.raises(link.LinkError, match="never happened"):
        link.swap(pair, 1, 1, attempts=2)
    assert [m.personality for m in pair.cores[0].party] == [1, 2]              # nothing was exchanged, and it said so


@pytest.mark.parametrize("state,summary,expected", [
    ((link.CB_MAIN_MENU, 0), False, 0), ((link.CB_SELECTED_MON, 0), False, B), ((link.CB_CONFIRM_TRADE_PROMPT, 0), False, B), (None, False, 0), ((link.CB_MAIN_MENU, 0), True, B),
    ((link.CB_HANDLE_TRADE_CANCELED, 0), False, A), ((5, 0), False, 0)])
def test_the_key_that_gets_back_to_the_main_menu(state, summary, expected):
    assert link._normalize_key(state, summary) == expected


@pytest.mark.parametrize("state,summary,target,downs,expected", [
    ((link.CB_MAIN_MENU, 0), False, 0, 0, (A, 0)),                              # on the slot: open its menu
    ((link.CB_MAIN_MENU, 0), False, 1, 0, (RIGHT, 0)),                          # slot 1 is right of slot 0
    ((link.CB_MAIN_MENU, 1), False, 1, 0, (A, 0)),
    ((link.CB_SELECTED_MON, 0), False, 1, 0, (DOWN, 1)),                        # SUMMARY first, TRADE second: two DOWNs (no wrap-around) reach TRADE even when one is lost
    ((link.CB_SELECTED_MON, 0), False, 1, 1, (DOWN, 2)),
    ((link.CB_SELECTED_MON, 0), False, 1, 2, (A, 2)),
    ((link.CB_CONFIRM_TRADE_PROMPT, 0), False, 1, 2, (A, 2)),                   # YES
    ((5, 0), False, 1, 2, (0, 2)),                                              # our choice is sent: wait for the partner
    ((link.CB_IDLE, 0), False, 1, 2, (0, 2)),
    (None, False, 1, 0, (0, 0)),
    ((link.CB_MAIN_MENU, 1), True, 1, 2, (B, 0)),                               # a SUMMARY on screen: back out
])
def test_each_core_gets_the_one_key_its_own_screen_needs(state, summary, target, downs, expected):
    assert link._pick_key(state, summary, target, 2, 2, downs) == expected


