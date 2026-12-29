"""Flying instead of walking (pure): when Fly beats the walk, and which visited town to fly to.

A watched run with Fly on the team walked from the Indigo Plateau back to Route 15 through Victory Road, Viridian Forest and Mt. Moon (a wild battle every few tiles, each
one a model decision), then to Saffron the same way and back — never once calling fly_to. The model picks places, not routes, so the travel code picks the cheaper way."""
from knowledge.distance import tiles_between

FLY_TILES = 40        # a flight (party menu, region map, fade out and in) costs about this many tiles of walking — and no wild battles
MIN_SAVING = 30       # fly only when it beats the walk by at least this many tiles: a short hop is not worth the menus


VR_FLOOR_TOLL = 150   # one floor-to-floor step inside Victory Road: three boulder floors that reload every time one is left (the puzzle, or its reverse) — each is a stretch of pushes, not a walk


def cave_toll(route, start=None) -> float:
    """The walking-tile equivalent of crossing Victory Road along `route` (route_to's steps): VR_FLOOR_TOLL for each warp BETWEEN its floors. Both the walk and every flight's remaining walk
    carry it, so it cancels where the cave is unavoidable and decides where it is not: a trip to the cave's 1F from the south goes through no floor warp (free), the same trip from the
    Plateau side is the whole cave backwards — so the Plateau is no landing for it, and every town south of the cave is. `start` is the map the route begins on: without it the first floor warp of a
    route that starts inside the cave went uncounted (2F -> 1F -> outside read as free, and the walk "to step outside and fly" ran the whole boulder puzzle backwards)."""
    from knowledge.map_graph import VICTORY_ROAD_MAPS
    toll, prev = 0.0, tuple(start[:2]) if start else None
    for _kind, _arg, dest in route or ():
        now = tuple(dest[:2])
        if prev in VICTORY_ROAD_MAPS and now in VICTORY_ROAD_MAPS and now != prev:
            toll += VR_FLOOR_TOLL
        prev = now
    return toll


def cheapest_flight(target, visited, leave: float = 0.0, here=None, rest=None):
    """(tiles-equivalent cost, town map) of the best visited town to fly to on the way to `target`, or None when no town has a way on. The arguments are best_flight's."""
    best = None
    for town in visited:
        town = tuple(town[:2])
        if here is not None and town == tuple(here[:2]):
            continue
        left = rest(town) if rest is not None else (0.0 if town == tuple(target[:2]) else tiles_between(town, tuple(target[:2])))
        if left is None:
            continue
        cost = leave + FLY_TILES + left
        if best is None or cost < best[0]:
            best = (cost, town)
    return best


def best_flight(walk, target, visited, leave: float = 0.0, here=None, rest=None):
    """(town map, tiles saved) of the best visited town to fly to on the way to the map `target`, or None when walking is as good.
    `walk` = estimated walking tiles to `target` (None = no walking route at all, so any flight wins); `visited` = the maps of the towns Fly can reach; `leave` = tiles to
    walk first to get outdoors (a Pokémon Center's door); `here` = the current map (flying to it is no flight). `rest(town)` overrides the remaining walk from a town (None = no way) — for a target that is one REGION of a split map."""
    best = cheapest_flight(target, visited, leave, here, rest)
    if best is None:
        return None
    saved = float("inf") if walk is None else walk - best[0]
    return (best[1], saved) if saved >= MIN_SAVING else None


def fly_nudge(thunder_badge: bool, got_hm02: bool, knower: str | None, capable: list, can_cut: bool) -> str:
    """The FLY line the observation shows until Fly is on the team (pure): HM02 is a free gift in the Route 16 house, and every long walk after the Thunder Badge is a string of
    wild battles a flight skips. '' once a Pokémon knows Fly, or before the Thunder Badge (Fly can't be used outside battle yet)."""
    if knower or not thunder_badge:
        return ""
    if not got_hm02:
        how = "" if can_cut else " (the house is past a Cut tree: a Pokémon that knows Cut — quest('cut'))"
        return ("FLY: HM02 Fly is a free gift from the woman in the Route 16 house, just west of Celadon — quest('fly') FIRST" + how + ", then teach_move('Fly') and "
                "fly_to(<town>) any visited town: heals, shops and gyms in one hop instead of long walks full of wild battles.")
    who = f" ({', '.join(dict.fromkeys(capable))} can learn it)" if capable else " (nobody in the party can learn it — team_report / pc('list', detail=true) show who can: a bird is ideal)"
    return f"FLY: HM02 Fly is in your TM Case but nobody knows it{who} — teach_move('Fly'), then fly_to(<town>) any visited town."
