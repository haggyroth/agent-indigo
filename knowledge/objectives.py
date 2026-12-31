"""The completionist run's one objective list (pure; no I/O): areas, Pokédex, quests and achievements — what is open HERE, and what is lost by moving on.

Information for the model, never a wall: nothing here stops a move. Every point of no return was read from the pret/pokefirered decomp; where an event cannot be told from the game's
flags, nothing is claimed. The snapshot of the game it reads is built by agent/objectives.py."""
from typing import Callable, NamedTuple

from knowledge import sevii, sweeps
from knowledge.gifts import QUEST_FOR
from knowledge.area_sweeps import AREAS
from knowledge.ferry import RAINBOW_STAGE, island_of_map
from knowledge.national_sources import NATIONAL_WILD
from knowledge.navigation import MAP_NAMES
from knowledge.places import place_name
from knowledge.ra_map import CHECKS
from knowledge.ra_set import ACHIEVEMENTS
from knowledge.wild_locations import WILD_LOCATIONS

# The town and the Gym of each badge bit: standing in either puts that Gym's trainers "here".
GYM_TOWNS = ((3, 2), (3, 3), (3, 5), (3, 6), (3, 7), (3, 10), (3, 8), (3, 1))
GYM_MAPS = ((6, 2), (7, 5), (9, 6), (10, 16), (11, 3), (14, 3), (12, 0), (5, 1))
LEADERS = ("Brock", "Misty", "Lt. Surge", "Erika", "Koga", "Sabrina", "Blaine", "Giovanni")

VAR_VERMILION_SCENE, SHIP_SAILED = 0x407E, 3                      # VermilionCity_EventScript_ExitSSAnne: the player got off and the ship left
VAR_ROUTE22_SCENE = 0x4054                                        # 1 = the optional first rival fight waits on Route 22; meeting the rival in Cerulean sets 2 and it is gone
SNORLAX_GONE = (0x054, 0x080)                                     # FLAG_HIDE_ROUTE_12_SNORLAX / _16_
SNORLAX = 143
LEGEND_FOUGHT = {144: 0x2BE, 145: 0x2BF, 146: 0x2BD, 150: 0x2BC}                 # FLAG_FOUGHT_*: the one-shot battle is over
BEASTS = (243, 244, 245)                                          # Raikou, Entei, Suicune: the roaming one (which of them follows the starter)


class Game(NamedTuple):
    """What the list reads from the game."""
    flag: Callable[[int], bool]
    var: Callable[[int], int]
    badges: int                              # badge bitmask
    owned: frozenset                         # species caught (Kanto numbers)
    here: tuple                              # current (bank, id)
    fought: frozenset = frozenset()          # Gym trainers this run really fought (the Leader's script marks the rest beaten)
    achievements: dict = {}                  # {id: 'yes' | 'probably' | 'no' | 'unknown'}
    quests: tuple = ()                       # (key, title, where) of the side quests open now
    hidden: bool = False                     # hidden items count too (a completionist run)
    national: frozenset = frozenset()        # national numbers caught (1-386)
    roamer_gone: bool = False                # the roaming beast was released and is no longer out there


class Objective(NamedTuple):
    kind: str                                # 'area' | 'hidden' | 'catch' | 'quest' | 'achievement'
    name: str
    left: str                                # what is still to do
    call: str = ""                           # the call that does it
    here: bool = False
    loses: str = ""                          # the event after which it is gone ('' = it stays)
    lost: bool = False
    achievement: str = ""                    # the achievement it counts for
    needs: str = ""                          # what the ferry still asks for before this can be reached ('' = reachable)


_MISSABLE_TITLES = {aid: title for aid, title, _d, _p, kind in ACHIEVEMENTS if kind == "missable"}
_TITLES = {aid: title for aid, title, _d, _p, _k in ACHIEVEMENTS}
_AREA_ACHIEVEMENT = {value: aid for aid, specs in CHECKS.items() for kind, value in specs if kind in ("sweep", "sweep_trainers", "sweep_items", "sweep_full", "items_full")}
_AREA_ACHIEVEMENT["Pewter Gym"] = 541904                          # its check reads the one trainer's flag rather than a sweep

# (achievement id, the event that ends the chance, has it happened and the thing was not done)
_EVENT_LOSSES: tuple = (
    (34776, "the battle in Oak's Lab is over", lambda g: g.flag(0x829) and not g.flag(600)),
    (34777, "you meet your rival in Cerulean City", lambda g: g.var(VAR_ROUTE22_SCENE) >= 2 and not any(g.flag(f) for f in (1609, 1610, 1611))),
    (541932, "both sleeping Snorlax are gone", lambda g: all(g.flag(f) for f in SNORLAX_GONE) and SNORLAX not in g.owned),
    (34806, "Articuno faints", lambda g: g.flag(0x2BE) and 144 not in g.owned),
    (34805, "Zapdos faints", lambda g: g.flag(0x2BF) and 145 not in g.owned),
    (34804, "Moltres faints", lambda g: g.flag(0x2BD) and 146 not in g.owned),
    (34807, "Mewtwo faints", lambda g: g.flag(0x2BC) and 150 not in g.owned),
    (34808, "the roaming beast faints or roars itself away", lambda g: g.roamer_gone and not any(b in g.national for b in BEASTS)),
)


def lost_species(g: Game) -> frozenset:
    """Kanto species that can no longer be had at all: a legendary whose one battle ended without a catch, Snorlax with both sleepers gone. The trade partner holds neither."""
    gone = {sid for sid, flag in LEGEND_FOUGHT.items() if sid not in g.owned and g.flag(flag)}
    if SNORLAX not in g.owned and all(g.flag(f) for f in SNORLAX_GONE):
        gone.add(SNORLAX)
    return frozenset(gone)


def area_left(area: str, g: Game) -> tuple:
    """(trainers, item balls, hidden items) of `area` that can STILL be done, as flag lists: what a passed point of no return took is not in them."""
    d = AREAS[area]
    bit = _gym_bit(area)
    badge = bit is not None and bool(g.badges >> bit & 1)
    beaten = (lambda f: f in g.fought) if bit is not None else g.flag
    trainers = [f for f in d["trainers"] if not beaten(f)]
    items = [f for f in d["items"] if not g.flag(f)]
    hidden = [f for f in d["hidden"] if not g.flag(f)]
    if area == "S.S. Anne" and g.var(VAR_VERMILION_SCENE) == SHIP_SAILED:
        return [], [], []
    if badge:                                                        # the Leader's script marked the rest beaten: they can no longer be fought
        trainers = []
    for hide_flag, name, members in d.get("vanish", []):
        if name in sweeps.VANISH_WHEN and g.flag(hide_flag):
            trainers = [f for f in trainers if f not in members]
    return trainers, items, hidden


def area_gone(area: str, g: Game) -> bool:
    """Has any part of `area` been lost for good, so that all of it can no longer be done?"""
    d = AREAS[area]
    bit = _gym_bit(area)
    if bit is not None:
        return bool(g.badges >> bit & 1) and any(f not in g.fought for f in d["trainers"])
    if area == "S.S. Anne":
        return g.var(VAR_VERMILION_SCENE) == SHIP_SAILED and any(not g.flag(f) for kind in ("trainers", "items", "hidden") for f in d[kind])
    return any(g.flag(hide_flag) and any(not g.flag(f) for f in members) for hide_flag, name, members in d.get("vanish", []) if name in sweeps.VANISH_WHEN)


def lost_achievements(g: Game) -> frozenset:
    """Achievements that can no longer be earned (a missable whose point of no return has passed)."""
    out = {aid for aid, _event, gone in _EVENT_LOSSES if gone(g)}
    out |= {aid for area, aid in _AREA_ACHIEVEMENT.items() if area_gone(area, g)}
    return frozenset(a for a in out if g.achievements.get(a) not in ("yes", "probably"))


def _count(n: int, noun: str) -> str:
    return f"{n} {noun}{'' if n == 1 else 's'}"


def _gym_bit(area: str) -> int | None:
    return sweeps.GYM_AREAS.index(area) if area in sweeps.GYM_AREAS else None


def island_lock(maps, g: Game) -> str:
    """What still stands between the player and these maps when they are on Sevii islands the ferry does not reach yet; '' when reachable, or not on an island."""
    islands = {i for m in maps if (i := island_of_map(m))}
    if not islands or island_of_map(g.here) in islands:
        return ""
    if max(islands) >= 4:                                              # the Rainbow Pass: Four to Seven Island
        return "" if g.var(sevii.VAR_ONE_ISLAND) >= RAINBOW_STAGE else "the Rainbow Pass (quest('sevii_ruby'), after the National Pokédex)"
    if g.var(sevii.VAR_ONE_ISLAND) >= 1 or g.flag(sevii.FLAG_VISITED_ONE_ISLAND):
        return ""
    return "the first trip to the Sevii Islands (quest('sevii_one_island'))"


def area_objective(area: str, g: Game) -> Objective | None:
    """What is left of one area, and how it could be lost; None when nothing is left to say."""
    d = AREAS[area]
    bit = _gym_bit(area)
    badge = bit is not None and bool(g.badges >> bit & 1)
    beaten = (lambda f: f in g.fought) if bit is not None else g.flag            # a Gym's flags stop meaning "fought" once the Leader is beaten
    trainers = [f for f in d["trainers"] if not beaten(f)]
    items = [f for f in d["items"] if not g.flag(f)]
    buried = [f for f in d["hidden"] if not g.flag(f)] if g.hidden else []
    if not trainers and not items and not buried:
        return None
    loses, lost, gone = "", False, 0
    if bit is not None:
        loses, lost = f"you beat {LEADERS[bit]}", badge
    elif area == "S.S. Anne":
        loses, lost = "you leave the ship after taking HM01 Cut", g.var(VAR_VERMILION_SCENE) == SHIP_SAILED
    else:
        for hide_flag, name, members in d.get("vanish", []):
            at_risk = [f for f in members if f in trainers]
            if not at_risk or name not in sweeps.VANISH_WHEN:
                continue
            if g.flag(hide_flag):
                trainers = [f for f in trainers if f not in at_risk]
                gone += len(at_risk)
            else:
                loses = sweeps.VANISH_WHEN[name].split(" — ")[0]
    left = ", ".join(_count(len(v), noun) for v, noun in ((trainers, "trainer"), (items, "item"), (buried, "hidden item")) if v)
    if not left and gone:                                            # only the vanished trainers were left
        lost, left, loses = True, _count(gone, "trainer"), "they left"
    here = sweeps.area_of_map(g.here) == area or (bit is not None and tuple(g.here) in (GYM_TOWNS[bit], GYM_MAPS[bit]))
    aid = _AREA_ACHIEVEMENT.get(area)
    title = _TITLES[aid] if aid and g.achievements.get(aid) != "yes" else ""
    needs = "" if lost else island_lock(d["maps"], g)
    return Objective("area", area, left, "" if lost or needs else f"quest('sweep {area}')", here and not lost, loses, lost, title, needs)


def catch_here(g: Game) -> list:
    """Species the current map's wild tables hold that are not caught yet, lowest level first: [(name, method)]."""
    from knowledge.dex_plan import name
    rows = []
    for sid, spots in WILD_LOCATIONS.items():
        if sid in g.owned:
            continue
        hit = next((r for r in spots if (r[0], r[1]) == tuple(g.here)), None)
        if hit:
            rows.append((hit[3], name(sid), hit[2]))
    for sid, spots in (NATIONAL_WILD.items() if g.national else ()):          # Johto's, on the Sevii Islands (only when the national dex numbers were read)
        hit = next((r for r in spots if (r[0], r[1]) == tuple(g.here)), None) if sid not in g.national else None
        if hit:
            rows.append((hit[3], name(sid), hit[2]))
    return [(n, method) for _lv, n, method in sorted(rows)]


def objectives(g: Game) -> list:
    out = [o for area in AREAS if (o := area_objective(area, g))]
    if g.hidden:                                                      # maps no named area covers: a sweep never goes there
        out += [Objective("hidden", place_name(m), _count(n, "hidden item"), "" if (needs := island_lock([m], g)) else "pick_up_items()", tuple(g.here) == m, needs=needs)
                for m, n in sweeps.hidden_outside_areas(g.flag)]
    if (wild := catch_here(g)):
        out.append(Objective("catch", place_name(g.here), ", ".join(n + ("" if m == "grass" else f" ({m})") for n, m in wild), "", True))
    town = MAP_NAMES.get(tuple(g.here), "")
    for key, title, where in g.quests:
        out.append(Objective("quest", key, title, f"quest('{key}')", bool(town) and town in where))
    for aid, event, gone in _EVENT_LOSSES:
        if g.achievements.get(aid) not in ("yes", "probably") and aid in _MISSABLE_TITLES:
            lost = bool(gone(g))
            errand = "" if lost else QUEST_FOR.get(aid, "")
            out.append(Objective("achievement", _MISSABLE_TITLES[aid], next(d for a, _t, d, _p, _k in ACHIEVEMENTS if a == aid), f"quest('{errand}')" if errand else "",
                                 loses=event, lost=lost))
    return out


def _line(o: Objective) -> str:
    text = f"• {o.name}: {o.left}"
    if o.achievement:
        text += f" [achievement '{o.achievement}']"
    if o.call:
        text += f" — {o.call}"
    if o.loses and not o.lost:
        text += f" (gone once {o.loses})"
    if o.needs:
        text += f" — needs {o.needs}"
    return text


def listing(objs: list, show_all: bool = False, limit: int = 8) -> str:
    """quest('todo'): what is open here, what can be lost, what cannot be reached yet, what already is lost, and how much is open elsewhere."""
    locked = [o for o in objs if o.needs and not o.lost]
    objs = [o for o in objs if o not in locked]
    here = [o for o in objs if o.here and not o.lost]
    losable = [o for o in objs if not o.here and o.loses and not o.lost]
    lost = [o for o in objs if o.lost]
    elsewhere = [o for o in objs if not o.here and not o.loses and not o.lost]
    parts = []
    cap = None if show_all else limit

    def block(title, rows):
        if not rows:
            return
        parts.append(f"{title} ({len(rows)}):")
        parts.extend(_line(o) for o in rows[:cap])
        if cap and len(rows) > cap:
            parts.append(f"  … and {len(rows) - cap} more (quest('todo all'))")
    block("OPEN HERE", here)
    block("CAN BE LOST — do these before the point of no return", losable)
    if show_all:
        block("OPEN ELSEWHERE", elsewhere)
    elif elsewhere:
        areas = sum(1 for o in elsewhere if o.kind == "area")
        quests = sum(1 for o in elsewhere if o.kind == "quest")
        parts.append(f"OPEN ELSEWHERE: {_count(areas, 'area')}, {_count(quests, 'side quest')} — quest('todo all') lists them.")
    if show_all:
        block("NOT REACHABLE YET", locked)
    else:
        for needs in dict.fromkeys(o.needs for o in locked):           # named, not counted: the model must not take them for open (nor forget them)
            names = [o.name for o in locked if o.needs == needs]
            parts.append(f"NOT REACHABLE YET ({len(names)}): {', '.join(names[:limit])}{' …' if len(names) > limit else ''} — needs {needs}.")
    block("ALREADY LOST", lost)
    return "\n".join(parts) if parts else "Nothing is left on the objective list."


def here_line(objs: list, limit: int = 3) -> str:
    """The observation's line: what is open here and what a step onward would lose; '' when there is nothing."""
    here = [o for o in objs if o.here and not o.lost and o.kind in ("area", "hidden", "catch", "quest")]
    if not here:
        return ""
    bits = []
    for o in here[:limit]:
        if o.kind in ("area", "hidden"):
            bits.append(f"{o.name} {o.left}" + (f" — GONE once {o.loses}" if o.loses else ""))
        elif o.kind == "catch":
            bits.append(f"uncaught here: {o.left}")
        else:
            bits.append(f"quest('{o.name}')")
    return f"TO DO HERE (optional, your call): {'; '.join(bits)}. quest('todo') lists everything open and what can still be lost."
