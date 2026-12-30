"""Shopping by what the mart actually sells, with spare money put to work, and the evolution stones (pure; no emulator)."""
from types import SimpleNamespace as NS

from knowledge.shop_stock import SHOPS
from knowledge.shopping import SOLD_STONES, compute_stock_plan, stone_wants


def sold_at(bank, mid):
    return set(next(items for b, m, _x, _y, items in SHOPS if (b, m) == (bank, mid)))


VERMILION = sold_at(9, 5)
FUCHSIA, SAFFRON, CELADON_2F, VIRIDIAN, INDIGO, CERULEAN = sold_at(11, 1), sold_at(14, 5), sold_at(10, 1), sold_at(5, 3), sold_at(13, 0), sold_at(7, 7)


def got(plan):
    return {l["item_id"]: l["qty"] for l in plan["lines"]}


def test_a_rich_player_gets_ultra_balls_where_they_are_sold_and_great_balls_where_they_are_not():
    assert 2 in got(compute_stock_plan({}, 5, 26000, FUCHSIA)) and 3 not in got(compute_stock_plan({}, 5, 26000, FUCHSIA))
    g = got(compute_stock_plan({}, 5, 26000, SAFFRON))
    assert 3 in g and 2 not in g and 21 in g                          # Saffron: Great Balls and Hyper Potions, no Ultra
    assert 3 in got(compute_stock_plan({}, 5, 26000, CELADON_2F))


def test_a_poor_player_buys_the_cheaper_tier_and_still_gets_potions():
    g = got(compute_stock_plan({}, 5, 3000, FUCHSIA))
    assert 3 in g and 22 in g and 2 not in g                          # ¥3000: Great Balls + Super Potions, not 2 Ultra Balls and nothing else


def test_spare_money_is_put_to_work_beyond_the_old_par_of_ten():
    plan = compute_stock_plan({4: 17, 13: 1}, 5, 26000, FUCHSIA)
    g = got(plan)
    assert g[22] >= 8 and g[23] >= 5 and g[24] >= 2 and 2 in g       # Super Potions, Full Heals, Revives, Ultra Balls
    assert plan["total"] > 15000 and plan["total"] <= 26000 - 500


def test_cheaper_balls_in_the_bag_count_half_toward_a_better_tier():
    full = got(compute_stock_plan({}, 5, 120000, FUCHSIA))[2]                  # enough money that the par, not the ball share, is what stops the buying
    assert got(compute_stock_plan({4: 17}, 5, 120000, FUCHSIA))[2] < full


def test_a_family_cannot_eat_all_the_money_and_the_total_never_exceeds_it():
    for money in (700, 1500, 3000, 8000, 26000, 60000):
        for sold in (FUCHSIA, SAFFRON, VIRIDIAN, INDIGO):
            plan = compute_stock_plan({}, 5, money, sold, reserve=500)
            assert plan["total"] <= max(0, money - 500), (money, plan)
    g = got(compute_stock_plan({}, 5, 8000, FUCHSIA, reserve=500))
    assert 22 in g and 3 in g                                         # ¥8000: both a ball tier and potions


def test_it_says_which_better_grade_another_mart_sells():
    assert "Ultra Ball" in compute_stock_plan({}, 5, 26000, CELADON_2F)["missing"]
    assert compute_stock_plan({}, 5, 26000, FUCHSIA)["missing"] in ([], ["Full Restore"])


def test_early_game_marts_still_work():
    g = got(compute_stock_plan({}, 0, 1000, VIRIDIAN, reserve=0))
    assert 4 in g and 13 in g
    assert compute_stock_plan({}, 0, 0, VIRIDIAN)["lines"] == []


def mon(species_id, name="X", nick=""):
    return NS(species_id=species_id, species_name=name, nickname=nick)


def test_stones_are_wanted_for_party_members_that_evolve_with_one_sold_at_the_dept_store():
    party = [mon(25, "Pikachu", "Sparky"), mon(58, "Growlithe"), mon(133, "Eevee"), mon(35, "Clefairy")]
    wants = stone_wants(party, {}, 20000)
    assert {w[0] for w in wants} == {96, 95}                          # Thunderstone, Fire Stone — not Eevee (three outcomes), not Clefairy (Moon Stone isn't sold)
    assert all(w[0] in SOLD_STONES for w in wants) and wants[0][1] in ("Sparky", "Growlithe")


def test_no_stone_is_wanted_when_one_is_held_unaffordable_or_nobody_evolves_with_it():
    party = [mon(25, "Pikachu")]
    assert stone_wants(party, {96: 1}, 20000) == []
    assert stone_wants(party, {}, 1000) == []
    assert stone_wants([mon(26, "Raichu")], {}, 20000) == []


# ── the League's shopping: Revives and Hyper Potions, not Max Potions and Full Restores ──────────────────────────────────

def test_the_plateau_clerk_buys_revives_first_and_max_potions_before_full_restores():
    plan = compute_stock_plan({}, 8, 11000, INDIGO, reserve=500)
    g = got(plan)
    assert g.get(24, 0) >= 3                                          # Revives are funded before the heals
    assert 19 not in g and g.get(20, 0) <= 3                          # no Full Restores while Max Potions are sold; few Max Potions at ¥2500
    assert "Hyper Potion" in plan["missing"]                          # and it says where the better value is


def test_a_mart_that_sells_hyper_potions_gets_hypers_and_revives_late():
    g = got(compute_stock_plan({}, 8, 20000, SAFFRON, reserve=500))
    assert g.get(21, 0) >= 7 and g.get(24, 0) >= 4                  # one Hyper Potion goes to the travel kit (a rope and a Repel)
    assert g.get(85) == 1 and g.get(84) == 1
    assert 20 not in g and 19 not in g


def test_the_late_family_shares_never_overspend():
    for money in (1500, 4000, 11000, 30000):
        for sold in (INDIGO, SAFFRON, FUCHSIA):
            assert compute_stock_plan({}, 8, money, sold, reserve=500)["total"] <= max(0, money - 500)


def test_a_hyper_mart_trip_is_wanted_from_seven_badges_with_money_unless_already_at_one():
    from knowledge.shopping import hyper_marts, wants_hyper_mart
    assert hyper_marts()[0] == (14, 5) and (12, 7) in hyper_marts() and all(b <= 14 for b, _m in hyper_marts())
    assert (2, 10) not in hyper_marts() and not wants_hyper_mart(8, 11000, (2, 10))          # the Sevii Trainer Tower: no road from Kanto, but buy there if standing in it
    assert wants_hyper_mart(8, 11000, (13, 0)) and not wants_hyper_mart(8, 11000, (14, 5))
    assert not wants_hyper_mart(8, 2000, (13, 0)) and not wants_hyper_mart(5, 11000, (13, 0))


# ── spare money is spent in proportion: the more yen, the more of everything (a watched run entered the League with ¥7,400 of ¥12,500) ───────────────────────────

LEAGUE_BAG = {14: 1, 18: 2, 17: 4, 15: 2, 16: 1, 24: 6, 23: 10, 3: 1, 2: 22, 1: 1}      # the bag that run held at Saffron: no Hyper Potion, 6 Revives, plenty of Ultra Balls


def test_a_rich_player_before_the_league_spends_nearly_all_of_it():
    plan = compute_stock_plan(LEAGUE_BAG, 8, 12552, SAFFRON, reserve=500)
    assert plan["total"] >= 10000                                                # it planned ¥8,700 (and bought ¥5,100 of it)
    assert got(plan)[21] >= 6                                                    # Hyper Potions, not a token two


def test_the_more_money_the_more_of_each_thing_the_market_sells():
    small, big = (got(compute_stock_plan({}, 8, m, SAFFRON, reserve=500)) for m in (8000, 30000))
    assert big[21] > small[21] and big.get(24, 0) >= small.get(24, 0)
    plain = [got(compute_stock_plan({}, 2, m, CERULEAN, reserve=500)) for m in (4000, 8000, 15000, 30000)]
    heals = [p.get(22, 0) + p.get(13, 0) for p in plain]
    assert heals == sorted(heals) and heals[-1] > heals[0] * 3                                         # potions grow with the purse, not stop at a fixed par


def test_it_spends_most_of_what_it_has_at_every_purse_size():
    for money in (4000, 8000, 15000, 30000):
        for badges, sold in ((2, CERULEAN), (5, FUCHSIA), (8, SAFFRON)):
            plan = compute_stock_plan({}, badges, money, sold, reserve=500)
            assert plan["total"] >= 0.8 * (money - 500) - 1500, (badges, money, plan["total"])
            assert plan["total"] <= money - 500


def test_what_one_family_cannot_spend_goes_to_the_others():
    full = {13: 30, 22: 30, 4: 50}                                               # potions and balls already at their ceilings: the money must go to the cures / nothing, never over budget
    plan = compute_stock_plan(full, 2, 20000, CERULEAN, reserve=500)
    assert plan["total"] <= 19500 and got(plan).get(22, 0) == 0


def test_a_late_mart_with_nothing_that_heals_does_not_turn_the_money_into_balls():
    """Watched run 2026-12-07: 8 badges, 0 Potions, ¥2,964 at Viridian — 10 Poké Balls (¥2,000) were bought on top of 11, and Saffron's Hyper Potions could no longer be paid for."""
    plan = compute_stock_plan({4: 11}, 8, 2964, VIRIDIAN, reserve=500)
    assert plan["total"] == 0 and not plan["lines"]
    assert got(compute_stock_plan({}, 8, 2964, VIRIDIAN, reserve=500)).get(4, 0) <= 1       # an empty bag still gets its first ball


def test_early_marts_still_stock_up_on_balls_when_money_is_spare():
    assert got(compute_stock_plan({}, 2, 20000, VIRIDIAN, reserve=500)).get(4, 0) > 10


def test_the_hints_say_where_shop_goes_so_the_model_does_not_pick_a_mart_itself():
    """Watched runs flew to Celadon one time and Saffron the next: the readiness hints named Saffron without saying when shop() itself goes there."""
    from knowledge.readiness import assess
    from knowledge.shopping import HYPER_DETOUR_YEN, shop_destination_note
    assert shop_destination_note(3, 20000) == ""                                    # early game: simply the nearest mart
    assert "Saffron" in shop_destination_note(8, HYPER_DETOUR_YEN) and "don't fly" in shop_destination_note(8, HYPER_DETOUR_YEN)
    poor = shop_destination_note(8, HYPER_DETOUR_YEN - 1)
    assert "nearest mart" in poor and f"¥{HYPER_DETOUR_YEN:,}" in poor
    mon = NS(species_id=26, species_name="Raichu", nickname="", level=47, current_hp=100, max_hp=100, move_names=["Slam", "", "", ""], move_ids=[], pp=[20, 0, 0, 0], status="healthy")
    shop = next(n.text for n in assess([mon], balls=20, potions=0, money=2000, gyms_beaten=list(range(8))) if n.code == "shop")
    assert "low on Potions" in shop and "nearest mart" in shop, shop
    rich = next(n.text for n in assess([mon], balls=20, potions=0, money=2600, gyms_beaten=list(range(8))) if n.code == "shop")      # ¥2,600 was too little for the old ¥3,600 bar and bought one Max Potion
    assert "Saffron" in rich, rich


# ── a late mart with no strong heal still sells what it has (shop() bought nothing twice at Vermilion, 8 badges, ¥2,328, 0 Potions) ─────────────

def test_vermilion_late_buys_super_potions():
    g = got(compute_stock_plan({4: 51}, 8, 2328, VERMILION, reserve=465))
    assert g == {22: 2}                                                # both the money allows: nothing else at this mart competes for it
    assert got(compute_stock_plan({4: 51, 22: 2}, 8, 928, VERMILION, reserve=185)) == {22: 1}      # and a second call makes up the three


def test_super_potions_are_a_stopgap_and_never_stocked_deep():
    g = got(compute_stock_plan({4: 51}, 8, 20000, VERMILION, reserve=500))
    assert g[22] == 8


def test_a_mart_with_better_heals_still_buys_those():
    assert 22 not in got(compute_stock_plan({}, 8, 20000, SAFFRON, reserve=500))
    assert 22 not in got(compute_stock_plan({}, 8, 11000, INDIGO, reserve=500))
