"""quest('hunt <species>'): where a wild species can be had and in what order to try the places (pure; no I/O). The spots come from knowledge.hunt_spots (generated from the decomp)."""
from game.constants import SPECIES_NAMES
from knowledge.hunt_spots import HUNT_SPOTS
from knowledge.navigation import MAP_NAMES
from knowledge.wild_locations import MAP_LABELS

SAFARI = frozenset({(1, 63), (1, 64), (1, 65), (1, 66)})
TANOBY_CHAMBERS = frozenset((2, i) for i in range(27, 34))       # Unown: nothing shows until the Tanoby Key puzzle is solved
GONE = frozenset({(1, 4)})                                       # the S.S. Anne's deck: the ship sails away
RODS = ("old rod", "good rod", "super rod")
_METHOD_ORDER = ("grass", "surf", "super rod", "good rod", "old rod", "rock smash")


def _key(name: str) -> str:
    text = str(name).lower().replace("♀", "f").replace("♂", "m")
    return "".join(ch for ch in text if ch.isalnum())


def species_by_name(query: str) -> int | None:
    """A wild species for a name (case / punctuation tolerant, unique prefix ok); None when it is not one."""
    q = _key(query)
    if not q:
        return None
    cands = {sid: _key(SPECIES_NAMES.get(sid, "")) for sid in HUNT_SPOTS}
    exact = [sid for sid, n in cands.items() if n == q]
    hits = exact or [sid for sid, n in cands.items() if n.startswith(q)]
    return hits[0] if len(hits) == 1 else None


def place(mp) -> str:
    return MAP_NAMES.get(tuple(mp)) or MAP_LABELS.get(tuple(mp)) or f"map {mp[0]}/{mp[1]}"


def describe(spot) -> str:
    """'Route 1 (grass L2-5, 50% of encounters)' for one (bank, map, method, lo, hi, percent)."""
    bank, mid, method, lo, hi, share = spot
    return f"{place((bank, mid))} ({method} L{lo}" + (f"-{hi}" if hi != lo else "") + f", {share}% of encounters)"


def blocker(spot, *, surf: bool, smash: bool, rods, tanoby: bool = True) -> str:
    """What stops the party hunting at `spot` right now; '' when nothing does (roads and story gates are go_to's to report)."""
    mp, method = (spot[0], spot[1]), spot[2]
    if mp in TANOBY_CHAMBERS and not tanoby:
        return "solve the Tanoby Key puzzle first"
    if method == "surf" and not surf:
        return "needs Surf and the Soul Badge"
    if method == "rock smash" and not smash:
        return "needs Rock Smash and the Marsh Badge"
    if method in RODS and method not in rods:
        return f"needs the {method.title()} (quest('{method.replace(' ', '_')}'))"
    return ""


def _share_bucket(share: int) -> int:
    return 0 if share >= 25 else 1 if share >= 10 else 2 if share >= 5 else 3


def plan(sid: int, *, here, side_of, distance, surf: bool, smash: bool, rods, tanoby: bool = True) -> tuple[list, list]:
    """(spots to try, best first; [(spot, why not)]). `side_of(map)` is the island group, `distance(map)` the routing steps from the player.

    Best first: this side of the water, outside the Safari Zone (¥500 a visit), a common encounter over a rare one, the map you stand on, then the nearest."""
    here = tuple(here)
    ready, blocked = [], []
    for spot in HUNT_SPOTS.get(sid, ()):
        if (spot[0], spot[1]) in GONE:
            continue
        why = blocker(spot, surf=surf, smash=smash, rods=rods, tanoby=tanoby)
        (blocked.append((spot, why)) if why else ready.append(spot))

    def key(spot):
        mp = (spot[0], spot[1])
        return (side_of(mp) != side_of(here), mp in SAFARI, _share_bucket(spot[5]), mp != here, distance(mp) if mp != here else 0,
                _METHOD_ORDER.index(spot[2]), -spot[5], mp)
    return sorted(ready, key=key), blocked


def here_line(mp) -> str:
    """'Wild on this map: Pidgey (grass 50%), …' — what a hunt can find where you stand ('' for a map with no wild Pokémon)."""
    mp = tuple(mp)
    rows = sorted((-r[5], SPECIES_NAMES.get(sid, f"#{sid}"), r[2]) for sid, spots in HUNT_SPOTS.items() for r in spots if (r[0], r[1]) == mp)
    return "Wild on this map: " + ", ".join(f"{n} ({method} {-share}%)" for share, n, method in rows) if rows else ""


def blocked_line(blocked: list, limit: int = 3) -> str:
    """One line per different reason, commonest spot first: why each way to get this species is shut."""
    seen: dict[str, tuple] = {}
    for spot, why in sorted(blocked, key=lambda b: -b[0][5]):
        seen.setdefault(why, spot)
    return "; ".join(f"{describe(spot)} — {why}" for why, spot in list(seen.items())[:limit])
