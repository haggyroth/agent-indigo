"""The completionist errands: what counts as collected, what blocks one, and how quest() reaches them."""
import pytest

from agent.lm_studio_client import AgentClient
from game.state import GameContext
from knowledge import gifts, ra_map, ra_set, story_beats


def _flags(*on):
    return lambda n: n in on


def _vars(**values):
    table = {int(k[1:], 16): v for k, v in values.items()}
    return lambda n: table.get(n, 0)


@pytest.mark.parametrize("gift", gifts.GIFTS, ids=lambda g: g.key)
def test_every_errand_collects_what_its_achievement_checks(gift):
    assert gift.achievement in {a[0] for a in ra_set.ACHIEVEMENTS}
    specs = ra_map.CHECKS[gift.achievement]
    if gift.key == "town_map":
        assert specs == (("item", 361),)
    else:
        assert sorted(arg for _kind, arg in specs) == sorted(gift.flags) and {kind for kind, _arg in specs} == {"flag"}


def test_the_coin_achievement_wants_all_twelve_hidden_piles_and_the_three_gifts():
    assert len(ra_map.CHECKS[541923]) == 15


def test_collected_needs_every_flag_or_the_var():
    coins, town_map = gifts.BY_KEY["gift_coins"], gifts.BY_KEY["town_map"]
    assert not gifts.collected(coins, _flags(*coins.flags[:-1]), _vars())
    assert gifts.collected(coins, _flags(*coins.flags), _vars())
    assert not gifts.collected(town_map, _flags(), _vars(x4058=1))
    assert gifts.collected(town_map, _flags(), _vars(x4058=2))


def test_each_blocker_says_what_to_do():
    assert "Pokédex" in gifts.blocker(gifts.BY_KEY["town_map"], _flags(), _vars(), 0)
    assert "Berry" in gifts.blocker(gifts.BY_KEY["powder_jar"], _flags(), _vars(), 0)
    assert "National" in gifts.blocker(gifts.BY_KEY["nugget"], _flags(), _vars(), 0)
    assert "catch 5 more" in gifts.blocker(gifts.BY_KEY["everstone"], _flags(), _vars(), 15)
    assert gifts.blocker(gifts.BY_KEY["everstone"], _flags(), _vars(), 20) == ""


def test_names_and_aliases_resolve_and_every_errand_is_named_for_its_achievement():
    assert gifts.resolve("hm06") == "rock_smash" and gifts.resolve("rival_route22") == "rival_route22" and gifts.resolve("brock") == ""
    for aid, key in gifts.QUEST_FOR.items():
        assert aid in ra_map.CHECKS and (key == "selphy" or gifts.resolve(key) == key)
    assert story_beats.BY_KEY["vs_seeker"].driver == "vs_seeker"


def test_quest_dispatches_the_errands():
    c = AgentClient.__new__(AgentClient)
    seen = []
    c._gift_quest = lambda key, auto: seen.append((key, auto)) or key
    assert (c._quest_tool("everstone"), c._quest_tool("HM06", auto_trainers=True)) == ("everstone", "rock_smash")
    assert seen == [("everstone", False), ("rock_smash", True)]


def _client(flags=(), variables=None, owned=0, money=0):
    c = AgentClient.__new__(AgentClient)
    values = variables or {}
    c.reader = type("R", (), {"detect_context": lambda s: GameContext.OVERWORLD, "read_flag": lambda s, n: n in flags, "read_var": lambda s, n: values.get(n, 0),
                              "read_pokedex": lambda s: (owned, owned), "read_money": lambda s: money, "count_item": lambda s, i: 0})()
    return c


def test_an_errand_answers_without_travelling_when_it_is_done_or_blocked():
    assert "already have" in _client(flags=(0x230,))._gift_quest("route1_potion")
    assert "Not yet" in _client(owned=3)._gift_quest("amulet_coin")
    assert "cost ¥850" in _client(money=10)._gift_quest("thirsty_girl")


@pytest.mark.parametrize("flags, stage, says", [((0x649,), 2, "already beat"), ((), 2, "gone for good"), ((), 0, "isn't waiting")])
def test_the_route_22_rival_is_only_walked_to_while_he_waits(flags, stage, says):
    assert says in _client(flags=flags, variables={gifts.VAR_ROUTE22: stage})._gift_quest("rival_route22")
