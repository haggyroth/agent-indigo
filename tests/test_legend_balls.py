"""A legendary needs balls (#legend-readiness): the hard stock gate, quest('legend_balls'), the walk-up state and the re-roll after a reload (no emulator)."""
from types import SimpleNamespace

from agent.lm_studio_client import AgentClient
from game.state import GameContext
from knowledge.one_shot import (DOORSTEP_SLOT, LEGEND_BALLS, LEGEND_BALLS_MIN, MAX_LEGEND_TRIES, SAVE_SLOT, protocol, reroll_frames, stock_up_first)


def test_a_poor_run_with_a_few_balls_is_stopped_and_told_where_money_comes_from():
    out = stock_up_first("Articuno", {2: 9, 3: 4}, 1448, sellable=0, silph_done=False, has_seeker=True)       # the watched run: 11 balls' worth, ¥1448
    assert out.startswith("Not ready for Articuno") and "quest('silph_co')" in out and "quest('rematch')" in out and "quest('sweep" in out and "quest('legend_balls')" in out
    assert "short" in out


def test_treasure_that_covers_the_cost_points_at_legend_balls_and_cash_points_at_the_shop():
    cost = (LEGEND_BALLS_MIN - 5) * 1200
    assert "treasure to sell: quest('legend_balls')" in stock_up_first("Zapdos", {2: 5}, 1000, sellable=cost)
    assert "shop(item='Ultra Ball'" in stock_up_first("Zapdos", {2: 5}, cost)


def test_a_master_ball_or_the_minimum_stock_passes_and_great_balls_count_half():
    assert stock_up_first("Mewtwo", {1: 1}, 0) == "" and stock_up_first("Mewtwo", {2: LEGEND_BALLS_MIN}, 0) == ""
    assert stock_up_first("Mewtwo", {2: 15, 3: 30}, 0) == ""                  # 15 + 30 // 2
    assert stock_up_first("Mewtwo", {2: 15, 3: 28}, 0) != ""


def test_every_reload_waits_a_different_number_of_frames():
    waits = [reroll_frames(n) for n in range(1, MAX_LEGEND_TRIES + 3)]
    assert len(set(waits)) == len(waits) and all(w > 60 for w in waits)


def test_the_protocol_tells_a_run_with_no_balls_that_a_reload_restores_them():
    out = protocol(144, 100, 100, {})
    assert f"load_state({SAVE_SLOT})" in out and "restores the bag" in out and f"slot {DOORSTEP_SLOT}" in out


def _client(*, balls=0, saved=(SAVE_SLOT, DOORSTEP_SLOT), tries=None, map_key=(1, 87)):
    c = AgentClient.__new__(AgentClient)
    lead = SimpleNamespace(species_id=144, species_name="ARTICUNO", current_hp=40, max_hp=161, personality=77, is_shiny=False)
    c.ticks = []
    c.mgba = SimpleNamespace(read32=lambda a: 0, tick=lambda n=1: c.ticks.append(n), saved_this_session=lambda s: s in saved)
    c.reader = SimpleNamespace(read_enemy_lead=lambda: lead, read_current_map=lambda: map_key, read_dex_owned=lambda s: False,
                               read_bag=lambda: {2: balls} if balls else {}, read_party=lambda: [], detect_context=lambda: GameContext.IN_BATTLE)
    c._wild_shiny = lambda: None
    c._battle_trapped = lambda: False
    c._advance_dialog = lambda: ""
    c._ball_thrown_at = 77
    c._legend_tries = tries
    c.nuzlocke = None
    return c


def test_out_of_balls_the_flee_is_refused_every_time_while_a_retry_is_left():
    c = _client()
    for _ in range(3):                                                       # not "again to give up": it never goes through while there are tries
        out = c._flee_battle()
        assert "load_state(9)" in out and "load_state(8)" in out and "try 1 of 5" in out


def test_once_the_tries_are_used_up_the_flee_gets_the_old_warn_once_path():
    c = _client(tries={(1, 87): MAX_LEGEND_TRIES})
    assert "no tries left" in c._flee_battle() and c._guard_warned == (77, "flee")      # asked again, the same key lets it through


def test_a_reload_counts_the_try_and_burns_frames_for_the_legends_states_only():
    c = _client()
    out = c._reroll_after_load(SAVE_SLOT)
    assert "Retry 1 of 5" in out and c.ticks == [reroll_frames(1)]
    c._reroll_after_load(DOORSTEP_SLOT)
    assert c._legend_tries == {(1, 87): 2} and c.ticks[-1] == reroll_frames(2)
    assert c._reroll_after_load(0) == "" and c._reroll_after_load(3) == ""    # any other slot is left alone
    assert _client(saved=())._reroll_after_load(SAVE_SLOT) == ""              # a slot not saved this session was not loaded


def test_catch_with_no_balls_at_a_legend_points_at_the_reload_not_the_mart():
    c = _client()
    c.mgba.read32 = lambda a: 0
    c.mgba.read8 = lambda a: 0
    out = c._catch()
    assert "load_state(9)" in out and "load_state(8)" in out and "shop()" not in out


# ── quest('legend_balls') ──────────────────────────────────────────────────────────────────────────────────────────
def _stocker(*, money, bag, treasure=0, seeker=False):
    from agent.skills.legend_balls import LegendBallsMixin
    from agent.skills.selling import SellMixin

    class C(LegendBallsMixin, SellMixin):
        pass
    c = C()
    st = SimpleNamespace(money=money, bag=dict(bag), treasure=treasure, log=[])
    c.st = st

    def sell():
        st.money += st.treasure
        st.log.append(("sell", st.treasure))
        st.treasure = 0
        return "Sold treasure."

    def buy(item, qty):
        st.log.append(("buy", qty))
        st.money -= qty * 1200
        st.bag[2] = st.bag.get(2, 0) + qty
        return f"Bought {qty}× Ultra Ball."
    c._sell, c._shop_for = sell, buy
    c._treasure_value = lambda: st.treasure
    c.reader = SimpleNamespace(detect_context=lambda: GameContext.OVERWORLD, read_bag=lambda: dict(st.bag), read_money=lambda: st.money,
                               read_flag=lambda f: False, read_key_items=lambda: [362] if seeker else [])
    return c


def test_legend_balls_sells_the_treasure_then_buys_what_the_money_covers():
    c = _stocker(money=2000, bag={2: 5}, treasure=40_000)
    out = c._legend_balls()
    assert [k for k, _ in c.st.log] == ["sell", "buy"] and ("buy", 35) in c.st.log
    assert "Ready" in out and c.st.bag[2] == 40


def test_legend_balls_with_too_little_money_buys_what_it_can_and_names_the_next_step():
    c = _stocker(money=6000, bag={2: 2}, seeker=True)
    out = c._legend_balls()
    assert c.st.log == [("buy", 5)] and "Still short" in out and "quest('rematch')" in out and "quest('silph_co')" in out


def test_legend_balls_with_a_master_ball_or_full_stock_does_nothing():
    for bag in ({1: 1}, {2: LEGEND_BALLS}):
        c = _stocker(money=100_000, bag=bag)
        c._legend_balls()
        assert c.st.log == []
