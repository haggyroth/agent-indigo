"""When a trip on foot uses a Repel, and what the Mart stocks for it (no emulator)."""
from knowledge.repel import MAX_REPEL, TRAVEL_MIN_TILES, travel_item
from knowledge.shopping import compute_stock_plan

FOREST = (1, 0)                      # wild Pokémon up to L6
TOWN = (3, 1)                        # no grass
VICTORY_ROAD = (1, 39)               # wild Pokémon up to L46
FAR = TRAVEL_MIN_TILES + 40


def pick(maps=(FOREST,), tiles=FAR, lead=40, steps=0, bag=None, team=6, uncaught=None):
    return travel_item(list(maps), tiles, lead, steps, {84: 3} if bag is None else bag, team, uncaught)


def test_a_long_walk_through_outgrown_grass_uses_a_max_repel():
    assert pick() == MAX_REPEL
    assert pick(maps=(TOWN, FOREST)) == MAX_REPEL


def test_the_longest_lasting_repel_in_the_bag_is_the_one_used():
    assert pick(bag={86: 5, 83: 2, 84: 1}) == 84
    assert pick(bag={86: 5, 83: 2}) == 83
    assert pick(bag={86: 5}) == 86
    assert pick(bag={4: 9}) is None


def test_no_repel_for_a_short_walk_a_running_repel_or_a_small_team():
    assert pick(tiles=TRAVEL_MIN_TILES - 1) is None
    assert pick(steps=120) is None
    assert pick(team=2) is None


def test_no_repel_where_it_would_keep_nothing_off():
    assert pick(maps=(TOWN,)) is None
    assert pick(maps=(VICTORY_ROAD,), lead=34) is None                 # most of Victory Road (average L38) is above such a lead


def test_a_completionist_keeps_the_grass_open_while_something_on_the_way_is_uncaught():
    weedle = 13                      # Viridian Forest
    assert pick(uncaught=lambda sid: sid == weedle) is None
    assert pick(uncaught=lambda sid: False) == MAX_REPEL
    assert pick(uncaught=lambda sid: sid == 150) == MAX_REPEL          # Mewtwo does not live on this route


FUCHSIA = {2, 3, 24, 23, 84, 21}


def stock(money, badges=8, bag=None, sold=FUCHSIA, **kw):
    return {ln["item_id"]: ln["qty"] for ln in compute_stock_plan(bag or {}, badges, money, sold, reserve=500, **kw)["lines"]}


def test_after_seven_badges_ultra_balls_are_bought_where_they_are_sold():
    got = stock(40_000)
    assert got.get(2, 0) >= 5 and 3 not in got


def test_a_champion_carries_far_more_ultra_balls():
    before, after = stock(120_000), stock(120_000, champion=True)
    assert after[2] >= 50 > before[2]


def test_the_league_still_gets_its_revives_and_hyper_potions_first():
    got = stock(40_000)
    assert got[24] >= 5 and got[21] >= 6


def test_a_thin_wallet_still_buys_great_balls():
    assert 2 not in stock(6_000)


def test_max_repels_are_bought_from_what_is_left_over_and_only_up_to_par():
    assert 1 <= stock(120_000)[84] <= 10
    assert stock(120_000, bag={84: 8}).get(84, 0) <= 2
    assert 84 not in stock(120_000, bag={84: 10})
    assert 84 not in stock(120_000, badges=3)
    assert 84 not in stock(120_000, sold=FUCHSIA - {84})


def test_the_plan_never_spends_more_than_the_money_it_has():
    for money in (1_000, 8_000, 30_000, 90_000):
        for champion in (False, True):
            assert compute_stock_plan({}, 8, money, FUCHSIA, reserve=500, champion=champion)["total"] <= max(0, money - 500)
