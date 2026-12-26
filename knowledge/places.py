"""The names of places, both ways: what the agent CALLS a map (place_name) and which map a name MEANS (find_place).

One table on purpose. The names shown to the model used to come from one list and the names go_to understood from another, shorter one: of 407 maps' own shown names, go_to did not
know 153 and took 48 to a different place ('Pewter City Mart' → Viridian's). Every name place_name() can print is in find_place()'s index, so it can always be given back to go_to.
"""
from __future__ import annotations

import re
import unicodedata
from difflib import get_close_matches
from functools import cache

from knowledge.navigation import MAP_NAMES

INDIGO_PLATEAU, POKECENTER = (3, 9), "Pokémon Center"

# What people call a place when neither the hand-written names nor the game's own name for the map say it.
_ALSO: dict[str, tuple[int, int]] = {
    "Pokemon League": INDIGO_PLATEAU, "Elite Four": INDIGO_PLATEAU, "Fighting Dojo": (14, 2), "Karate Dojo": (14, 2), "Oak's Laboratory": (4, 3),
    "Home": (4, 0), "My house": (4, 0), "Mom's house": (4, 0), "Route 4 Magikarp House": (16, 0), "Cycling Road": (3, 35), "Seagallop Terminal": (3, 5),
    "Day Care": (17, 0), "Pokemon Lab": (12, 1),
}
_POSSESSIVE = re.compile(r"\b(Player|Rival|Lorelei|Bruno|Agatha|Lance|Champion|Warden|Copycat|Professor Oak)s\b")


def _spaced(label: str) -> str:
    return re.sub(r"(?<=[a-z])(?=[A-Z0-9])|(?<=[A-Z])(?=[A-Z][a-z])", " ", label.replace("_", " "))


def _game_words(label: str) -> str:
    """The game's own map name in words: 'SSAnne_1F_Room1' → 'S.S. Anne 1F Room 1', 'PewterCity_PokemonCenter_1F' → 'Pewter City Pokémon Center'."""
    words = _spaced(label).replace("SS Anne", "S.S. Anne").replace("Silph Co", "Silph Co.").replace("Mt ", "Mt. ").replace("Digletts", "Diglett's")
    words = re.sub(r"Pokemon Center(?: 1F)?(?= |$)", POKECENTER, words)
    return re.sub(r" +", " ", _POSSESSIVE.sub(r"\1's", words)).strip()


@cache
def _labels() -> dict[tuple[int, int], str]:
    from knowledge.area_facts import MAP_IDS
    return {tuple(ids): label for label, ids in MAP_IDS.items()}


def place_name(mp) -> str:
    """What to call a map: its hand-written name, else the game's own name in words ('Saffron City Gym'). Never a guess: a map nobody named is 'map 14,3'."""
    mp = tuple(mp)[:2]
    return MAP_NAMES.get(mp) or _game_words(_labels().get(mp, "")) or f"map {mp[0]},{mp[1]}"


def normal(text: str) -> str:
    """A name as it is compared: no case, accents, dots or apostrophes, and one spelling for the words people write several ways."""
    t = "".join(c for c in unicodedata.normalize("NFKD", str(text).lower()) if not unicodedata.combining(c))
    t = re.sub(r"[^a-z0-9]+", " ", re.sub(r"[.'’`]", "", t))
    t = re.sub(r"\bpoke ?mart\b", "mart", re.sub(r"\bpoke(?:mon)? ?cent(?:er|re)\b", "pokemon center", t))
    t = re.sub(r"\bday care\b", "daycare", re.sub(r"\bdepartment store\b", "dept store", re.sub(r"\bmount\b", "mt", t)))
    return re.sub(r"\broute(?=\d)", "route ", re.sub(r"^\s*(?:the|to) ", "", t)).strip()


@cache
def _index() -> tuple[dict[str, tuple[int, int]], dict[str, tuple[int, int]]]:
    """(every full name → its map, every shorter form that means one map only → that map)."""
    from knowledge.ferry import harbor_name
    from knowledge.map_graph import MAP_KIND, MAP_WARPS
    from knowledge.shop_stock import SHOP_NAMES
    full: dict[str, tuple[int, int]] = {}
    short: dict[str, set] = {}
    maps = sorted(set(MAP_NAMES) | set(MAP_WARPS) | set(_labels()))
    for source in (place_name, SHOP_NAMES.get, lambda m: _game_words(_labels().get(m, "")), lambda m: _spaced(_labels().get(m, "")), harbor_name):      # the shown name wins
        for m in maps:
            if name := source(m):
                full.setdefault(normal(name), m)
    for name, m in _ALSO.items():
        full.setdefault(normal(name), m)
    for name, m in list(full.items()):
        if MAP_KIND.get(m) == "gym":
            continue                                       # 'Pewter Gym' stays the "gym" waypoint: the next gym owed
        town = re.match(r"(.+?) (?:city|town|island)(?: (.+))?$", name)
        if town:
            short.setdefault(f"{town[1]} {town[2] or ''}".strip(), set()).add(m)                       # 'pewter mart', 'cerulean'
            if town[2] and town[2] != "exterior":
                short.setdefault(town[2], set()).add(m)                                                   # 'professor oaks lab': one map only, or it is dropped below
        if name.endswith(" 1f"):
            short.setdefault(name[:-3], set()).add(m)                                                    # a building by its ground floor
    for name, m in list(short.items()):
        if name.endswith(" 1f") and len(m) == 1:
            short.setdefault(name[:-3], set()).update(m)
    return full, {name: next(iter(m)) for name, m in short.items() if len(m) == 1 and name not in full}


def find_place(name: str) -> tuple[int, int] | None:
    """The one map `name` means, or None when no map has that name (or several could be meant)."""
    full, short = _index()
    key = normal(name)
    return full.get(key) or short.get(key)


def similar_places(name: str, limit: int = 5) -> list[str]:
    """Names a wrong one may have meant, for the reply to it."""
    key, full = normal(name), _index()[0]
    words = set(key.split())
    near = [n for n in full if words and words <= set(n.split())] or get_close_matches(key, full, n=limit, cutoff=0.7)
    return list(dict.fromkeys(place_name(full[n]) for n in near))[:limit]
