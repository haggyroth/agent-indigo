"""The trade partner's stock (#363, run modes): the generated FireRed exclusives, the one-per-save species, how the partner states deal them out, and that all 151 can be had."""
from agent.skills.linkpartner import GROUP_SIZE, partner_groups, partner_slot
from agent.tools import TOOLS
from game.constants import SPECIES_NAMES
from knowledge.dex_sources import EVOLVES_FROM
from knowledge.exclusives import FIRERED_ONLY
from knowledge.partner_stock import ONE_PER_SAVE, STOCK, why


def test_the_exclusives_are_the_seven_base_forms():
    assert sorted(SPECIES_NAMES[s].title() for s in FIRERED_ONLY) == ["Ekans", "Electabuzz", "Growlithe", "Oddish", "Psyduck", "Scyther", "Shellder"]
    assert not set(FIRERED_ONLY) & set(EVOLVES_FROM)                       # an evolved form is evolved, not traded for
    assert all(1 <= lv <= 100 and where for lv, where in FIRERED_ONLY.values())


def test_every_partner_species_has_one_slot_in_one_partner_state():
    groups = partner_groups()
    assert sorted(s for ids in groups.values() for s in ids) == sorted(STOCK)
    assert all(1 <= len(ids) <= GROUP_SIZE for ids in groups.values())
    for sid in STOCK:
        group, slot = partner_slot(sid)
        assert groups[group][slot - 1] == sid and 1 <= slot <= GROUP_SIZE   # slot 0 is the partner's own lead


def test_the_partner_stock_is_the_exclusives_plus_the_one_per_save_species():
    assert sorted(SPECIES_NAMES[s].title() for s in ONE_PER_SAVE) == ["Bulbasaur", "Charmander", "Eevee", "Hitmonchan", "Hitmonlee", "Kabuto", "Mew", "Omanyte", "Squirtle"]
    assert not set(ONE_PER_SAVE) & set(FIRERED_ONLY) and set(STOCK) == set(ONE_PER_SAVE) | set(FIRERED_ONLY)
    assert all(1 <= lv <= 100 for lv in STOCK.values()) and all(why(s) for s in STOCK)


def test_all_151_kanto_species_can_be_had_with_the_partner():
    """One save: the wild tables, evolutions (level, stone, trade — the partner does the trade ones), the in-game trades, the gifts / statics / prizes, and the partner's stock."""
    from knowledge.dex_plan import SPECIAL, choice_spent, wild_spot
    from knowledge.dex_sources import TRADES
    # one playthrough's choices: the Bulbasaur starter, Hitmonlee, the Helix Fossil, Vaporeon
    chosen = {1, 106, 138, 134}
    have = {s for s in range(1, 152) if wild_spot(s)} | set(STOCK) | chosen
    have |= {s for s in SPECIAL if not choice_spent(s, chosen)}
    while True:
        more = {s for s, (pre, _how) in EVOLVES_FROM.items() if pre in have} | {s for s, (want, _p) in TRADES.items() if want in have}
        if more <= have:
            break
        have |= more
    assert sorted(set(range(1, 152)) - have) == []


def test_the_tool_description_names_every_partner_species():
    tool = next(t["function"] for t in TOOLS if t["function"]["name"] == "link_trade")
    for sid in STOCK:
        assert SPECIES_NAMES[sid].title() in tool["description"], sid


def test_a_wild_moveset_follows_the_game_level_up_order_and_drops_the_oldest():
    from game.constants import MOVE_NAMES
    from knowledge.movelearn import moves_at
    names = lambda sid, lv: [MOVE_NAMES[m] for m in moves_at(sid, lv)]       # noqa: E731
    assert names(1, 10) == ["Tackle", "Growl", "Leech Seed", "Vine Whip"]
    assert names(1, 15) == ["Leech Seed", "Vine Whip", "Poison Powder", "Sleep Powder"]    # two moves at 15: the oldest two make room
    assert moves_at(1, 0) == [] and moves_at(999, 50) == []


def test_every_partner_species_knows_something_at_its_level():
    from knowledge.movelearn import moves_at
    for sid, lv in STOCK.items():
        assert 1 <= len(moves_at(sid, lv)) <= 4, sid
