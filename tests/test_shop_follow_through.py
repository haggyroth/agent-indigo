"""shop() follows through: a purchase that comes up short (a dropped press on the quantity box) is retried for the rest, and a mart named in full is THAT mart."""
from types import SimpleNamespace

import pytest

pytest.importorskip("openai")
from agent.lm_studio_client import AgentClient  # noqa: E402
from knowledge.shop_stock import SHOPS  # noqa: E402

SAFFRON = (14, 5)
SOLD = sorted(next(set(i) for b, m, _x, _y, i in SHOPS if (b, m) == SAFFRON))


def _shop_client(money, bag, buys):
    """A client standing in Saffron's mart; `buys` is what each _buy_one_item call comes back with, in order."""
    c = AgentClient.__new__(AgentClient)
    state = {"money": money, "calls": []}
    c.reader = SimpleNamespace(read_money=lambda: state["money"], read_bag=lambda: dict(bag), read_current_map=lambda: SAFFRON, read_flag=lambda f: True, read_party=lambda: [])
    c.ltm = SimpleNamespace(data={"badges_earned": 8})
    c._viridian_mart_closed = lambda: ""
    c._hyper_mart = lambda: None
    c._at_a_shop = lambda: True
    c._clerk_approach = lambda xy: ((2, 5), "Up")
    c._open_buy_menu = lambda a, f: True
    c._close_buy_menu = lambda: None
    c._shop_item_list = lambda: list(SOLD)
    script = {iid: list(v) for iid, v in buys.items()}

    def buy(iid, qty, unit):
        state["calls"].append((iid, qty))
        got = script[iid].pop(0) if script.get(iid) else qty                              # unscripted: it buys what it is asked
        state["money"] -= got * unit
        return got
    c._buy_one_item = buy
    return c, state


def test_a_purchase_that_comes_up_short_is_retried_for_the_rest():
    c, state = _shop_client(12552, {}, {21: [2]})
    out = c._shop()
    hyper = [q for i, q in state["calls"] if i == 21]
    assert len(hyper) == 2 and hyper[1] == hyper[0] - 2                              # asked for the 3 still missing, once
    assert f"{hyper[0]}× Hyper Potion" in out


def test_a_second_miss_gives_up_without_looping_forever():
    c, state = _shop_client(12552, {}, {21: [2, 0]})
    c._shop()
    assert len([1 for i, _q in state["calls"] if i == 21]) == 2


def test_a_list_that_stopped_taking_input_is_not_retried():
    c, state = _shop_client(12552, {}, {21: [-1]})
    c._shop()
    assert [i for i, _q in state["calls"]].count(21) == 1                             # -1: the list is dead — no second try at it (and the existing early exit stands)


def _nav_client(here=(10, 1)):
    c = AgentClient.__new__(AgentClient)
    c.reader = SimpleNamespace(read_current_map=lambda: here, read_player_pos=lambda: (3, 2))
    return c


def test_a_mart_named_in_full_resolves_to_that_mart_not_the_nearest_one():
    c = _nav_client()                                                                 # standing in the Celadon Dept. Store, asking for Saffron's mart
    assert c._resolve_destination("Saffron City Poké Mart")[0] == SAFFRON
    assert c._resolve_destination("saffron city poke mart")[0] == SAFFRON
    assert c._resolve_destination("Mart")[0] is not None                              # the bare waypoint is still "the nearest"
