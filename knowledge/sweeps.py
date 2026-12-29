"""Area completion, read from the game's own flags (pure; the data is knowledge/area_sweeps.py, generated from the decomp — #366).

Every trainer has a defeat flag, every item ball a FLAG_HIDE_* that is set once it is taken, every hidden item a flag set once found; `progress` counts them per named area. Information for
the model — which areas are half-finished, what a missable area would cost to leave — never a wall, and nothing here walks anywhere (the `sweep(area)` driver is a separate step)."""
from knowledge.area_sweeps import AREAS, HIDDEN

# (area, flag whose being SET ends the chance, why, what the model can still do) — only areas where leaving really loses things (verified in the decomp / the game).
MISSABLE = {
    "S.S. Anne": (0x237, "the ship sails once you have HM01 Cut from the Captain", "finish its trainers and items before you take Cut (quest('cut'))"),   # FLAG_GOT_HM01
}

# Trainers that VANISH when a script sets their hide flag (the generated `vanish` rows: the decomp's map JSON object flag + the script that sets it): flag name -> the event, in the player's terms.
VANISH_WHEN = {
    "FLAG_HIDE_MISC_KANTO_ROCKETS": "you beat Giovanni in the Viridian Gym (the last Gym) — the Rocket Grunts in the Rocket Hideout and on Mt. Moon's B2F go home",
    "FLAG_HIDE_SILPH_ROCKETS": "you beat Giovanni on Silph Co. 11F — every Rocket and scientist in the building leaves",
    "FLAG_HIDE_FIVE_ISLAND_ROCKETS": "you beat the Rocket Admin in Five Island's warehouse — the Rockets on Five Island and Outcast Island leave",
}

MAP_AREA = {m: area for area, d in AREAS.items() for m in d["maps"]}      # (bank, id) -> area name (a map belongs to at most one named area)


# The Gym areas per badge bit. Beating a Leader runs `set_gym_trainers`, which sets EVERY one of that Gym's trainer flags, fought or not, so after the badge the flag no longer says who was
# fought.
GYM_AREAS: tuple[str, ...] = tuple(f"{town} Gym" for town in ("Pewter", "Cerulean", "Vermilion", "Celadon", "Fuchsia", "Saffron", "Cinnabar", "Viridian"))
GYM_TRAINER_FLAGS: dict[int, tuple[int, ...]] = {bit: tuple(AREAS[a]["trainers"]) for bit, a in enumerate(GYM_AREAS)}
ALL_GYM_TRAINER_FLAGS = frozenset(f for flags in GYM_TRAINER_FLAGS.values() for f in flags)


def gym_trainers_beaten_now(badge_bits: int, flag_set) -> set[int]:
    """Gym trainer flags that are set while their Gym's badge is NOT yet held: those trainers were really fought (the Leader sets the badge before `set_gym_trainers`, in the same frame)."""
    return {f for bit, flags in GYM_TRAINER_FLAGS.items() if not badge_bits >> bit & 1 for f in flags if flag_set(f)}


def open_hidden(map_key, flag_set) -> list[tuple]:
    """(flag, x, y, item, underfoot) of every hidden item lying on this map now: its flag is unset (a renewable one that has come back counts)."""
    return [(f, x, y, item, under) for f, x, y, item, under, _renewable in HIDDEN.get(tuple(map_key), []) if not flag_set(f)]


def open_items(map_key, flag_set) -> list[tuple[int, int, int]]:
    """(flag, x, y) of the item balls still lying on this map, on screen or not: an item ball's flag is set once it is taken. A map in no named area has none on record."""
    key = tuple(map_key)
    area = MAP_AREA.get(key)
    return [(f, x, y) for f, m, x, y in AREAS[area]["item_pos"] if tuple(m) == key and not flag_set(f)] if area else []


def area_hidden(area: str) -> list[tuple]:
    """(flag, map, x, y) of the area's one-time hidden items, taken or not."""
    wanted = set(AREAS[area]["hidden"])
    return [(f, m, x, y) for m in AREAS[area]["maps"] for f, x, y, *_ in HIDDEN.get(m, []) if f in wanted]


def hidden_outside_areas(flag_set) -> list[tuple]:
    """[(map, n)] of the maps in NO named area that still hold one-time hidden items (the Underground Paths, the towns the areas leave out) — a sweep never visits them."""
    out = [(m, sum(1 for f, *_rest, renewable in rows if not renewable and not flag_set(f))) for m, rows in HIDDEN.items() if m not in MAP_AREA]
    return [(m, n) for m, n in out if n]


def area_of_map(map_key) -> str | None:
    return MAP_AREA.get(tuple(map_key))


def progress(area: str, flag_set) -> dict:
    """{'trainers': (done, total), 'items': (done, total), 'hidden': (done, total)} for one area. `flag_set(n) -> bool`."""
    d = AREAS[area]
    return {kind: (sum(1 for f in d[kind] if flag_set(f)), len(d[kind])) for kind in ("trainers", "items", "hidden")}


def remaining(prog: dict, hidden: bool = False) -> int:
    return sum(t - done for kind, (done, t) in prog.items() if hidden or kind != "hidden")


def complete(prog: dict, hidden: bool = True) -> bool:
    return remaining(prog, hidden) == 0


def gone_trainers(area: str, flag_set) -> list[int]:
    """Trainers of `area` never beaten who left at a story event: nobody is there to fight, so they are not "left to do"."""
    return sorted({f for hide_flag, _name, members in AREAS[area].get("vanish", []) if flag_set(hide_flag) for f in members if not flag_set(f)})


def line(area: str, prog: dict, gone: int = 0) -> str:
    """'Mt. Moon: 11/11 trainers, 6/10 items, 2/8 hidden items (an Itemfinder finds most)' — kinds the area does not have are left out. `gone`: how many trainers left unbeaten."""
    lost = f" ({gone} went away unbeaten and can no longer be fought)" if gone else ""
    parts = [f"{done}/{total} {label}" + (lost if kind == "trainers" else "")
             for (kind, label) in (("trainers", "trainers"), ("items", "items"), ("hidden", "hidden items")) for done, total in [prog[kind]] if total]
    return f"{area}: " + ", ".join(parts)


def vanish_notes(area: str, flag_set) -> list[str]:
    """Advice lines for trainers of `area` that will vanish at a story event and are still unbeaten: how many, and what the event is. [] when none (or the event has already happened)."""
    out = []
    for hide_flag, name, trainer_flags in AREAS[area].get("vanish", []):
        left = [f for f in trainer_flags if not flag_set(f)]
        if left and not flag_set(hide_flag) and name in VANISH_WHEN:
            out.append(f"⚠ {area}: {len(left)} of its {len(trainer_flags)} trainers vanish when {VANISH_WHEN[name]}; fight them first if you want them (your call).")
    return out


def missable_note(area: str, prog: dict, flag_set) -> str:
    """The advice when this area would be lost by moving on and it is not finished ('' otherwise): what would be missed and what to do. Never a wall."""
    parts = vanish_notes(area, flag_set)
    rule = MISSABLE.get(area)
    if rule and not flag_set(rule[0]) and remaining(prog):
        parts.insert(0, f"⚠ {area}: {prog['trainers'][1] - prog['trainers'][0]} trainers and {prog['items'][1] - prog['items'][0]} items still open — {rule[1]}; "
                        f"{rule[2]} if you want them (your call).")
    return "\n".join(parts)


def started(flag_set) -> list[tuple[str, dict]]:
    """Areas with some progress but not all of it, most complete first — the half-finished ones. An area whose only open trainers have gone away is as finished as it can be."""
    out = []
    for area in AREAS:
        p = progress(area, flag_set)
        done = sum(d for d, _t in p.values())
        total = sum(t for _d, t in p.values())
        if 0 < done < total - len(gone_trainers(area, flag_set)):
            out.append((done / total, area, p))
    return [(a, p) for _r, a, p in sorted(out, reverse=True)]
