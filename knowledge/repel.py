"""When a Repel is the right call (pure). Repel keeps off every wild Pokémon whose level is below the lead's, for 100 / 200 /
250 steps (Repel / Super / Max). Since go_to hands each wild encounter to the model, a Repel is the cheap answer to routes full of
Pokémon that are no use: too weak to train on, nothing worth catching, and a party that just wants to get somewhere."""
from knowledge.encounters import LAND_LEVELS
from knowledge.wild_locations import WILD_LOCATIONS

VAR_REPEL_STEP_COUNT = 0x4020
REPEL_IDS = (86, 83, 84)               # Repel, Super Repel, Max Repel (cheapest first)
MAX_REPEL = 84
MIN_TEAM = 4                           # a smaller team should be catching, not repelling
TRAVEL_MIN_TILES = 60                  # a shorter walk meets a handful of wild Pokémon at most: not worth one


def travel_item(maps, tiles: float, lead_level: int, steps_left: int, bag: dict[int, int], team_size: int, uncaught=None) -> int | None:
    """The Repel to use before walking about `tiles` tiles through `maps` (the trip's maps, current first), or None. Only when none is running, the team is built, the walk is long, and on at
    least one map on the way the AVERAGE wild level is below the lead's — most encounters there are kept off (it used to want every last one below, so a L45 lead walked Victory Road, average
    L38, top L46, with the Repels in the Bag). `uncaught(species id)` (a completionist run) keeps the grass open wherever something is still to be caught.
    The longest-lasting Repel in the Bag is the one used."""
    have = [i for i in reversed(REPEL_IDS) if bag.get(i)]
    if not have or steps_left > 0 or team_size < MIN_TEAM or tiles < TRAVEL_MIN_TILES:
        return None
    maps = {tuple(m[:2]) for m in maps}
    if not any(m in LAND_LEVELS and LAND_LEVELS[m][1] < lead_level for m in maps):
        return None
    if uncaught and any(uncaught(sid) for sid, spots in WILD_LOCATIONS.items() if any((b, n) in maps and "rod" not in how for b, n, how, _lo, _hi in spots)):
        return None
    return have[0]


def note(cur, lead_level: int, steps_left: int, repels: int, team_size: int, wanted_here: bool = False) -> str:
    """One observation line, or ''."""
    if steps_left > 0:
        return f"Repel active: {steps_left} steps left (wild Pokémon up to L{lead_level} stay away)."
    rng = LAND_LEVELS.get(tuple(cur))
    if not repels or rng is None or team_size < MIN_TEAM or wanted_here or lead_level < rng[2]:
        return ""
    return (f"Every wild Pokémon here is L{rng[2]} or lower and your lead is L{lead_level}: use_item('Repel') keeps them off while you "
            "travel (skip it if you want to catch or train here).")
