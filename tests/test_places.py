"""One table of place names (knowledge/places.py): whatever the agent calls a map, go_to understands — and takes the player to that map."""
import pytest

from knowledge.map_graph import MAP_KIND, MAP_WARPS
from knowledge.navigation import MAP_NAMES
from knowledge.places import _index, find_place, normal, place_name, similar_places
from knowledge.shop_stock import SHOP_NAMES

ALL_MAPS = sorted(set(MAP_WARPS) | set(MAP_NAMES))


def test_every_name_shown_for_a_map_means_that_map():
    wrong = {m: (place_name(m), find_place(place_name(m))) for m in ALL_MAPS if find_place(place_name(m)) != m}
    assert not wrong


def test_no_map_is_shown_as_bare_numbers_and_no_two_share_a_name():
    names = [place_name(m) for m in ALL_MAPS]
    assert not [n for n in names if n.startswith("map ")] and len(set(map(normal, names))) == len(names)


def test_every_shop_name_means_that_shop():
    assert {m: find_place(n) for m, n in SHOP_NAMES.items()} == {m: m for m in SHOP_NAMES}


@pytest.mark.parametrize("said,means", [
    ("Pewter City Mart", (6, 3)), ("pewter mart", (6, 3)), ("Pewter City Poké Mart", (6, 3)), ("Cerulean City Pokémon Center", (7, 3)), ("Cerulean Pokemon Center", (7, 3)),
    ("Viridian City Pokemon Center 1F", (5, 4)), ("Viridian City Pokemon Center 2F", (5, 5)), ("Viridian City Gym", (5, 1)), ("Silph Co. 3F", (1, 49)), ("Silph Co 3F", (1, 49)),
    ("Mt Moon 1F", (1, 1)), ("Mount Moon 1F", (1, 1)), ("Digletts Cave", (1, 37)), ("route1", (3, 19)), ("Cerulean", (3, 3)), ("the Pokémon League", (3, 9)), ("Elite Four", (3, 9)),
    ("Professor Oak's Lab", (4, 3)), ("Fighting Dojo", (14, 2)), ("Department Store", (10, 0)), ("Day Care", (17, 0)), ("Copycat's House", (14, 0)), ("Route 4 Magikarp House", (16, 0)), ("Route 4 Pokémon Center", (16, 0)),
])
def test_the_ways_people_write_a_place(said, means):
    assert find_place(said) == means


@pytest.mark.parametrize("said", ["Mart", "Poké Mart", "Pokemon Center", "the Pokémon Center", "Gym", "Pewter Gym", "House", "exterior", "", "Atlantis"])
def test_a_waypoint_or_an_ambiguous_name_is_not_one_place(said):
    assert find_place(said) is None                         # "the nearest Mart", "the next gym": go_to decides


def test_a_short_form_never_hides_a_full_name():
    full, short = _index()
    assert not set(full) & set(short) and not [n for n, m in short.items() if MAP_KIND.get(m) == "gym"]


def test_a_wrong_name_gets_suggestions():
    assert "Pewter Museum 1F" in similar_places("museum") and "Celadon Game Corner" in similar_places("Celadon Gamecorner") and similar_places("zzzz") == []
