"""Where the experience is once the wild grass stops paying (pure; the data is generated — knowledge/trainer_xp_data.py).

Gen III experience depends only on the FOE (base yield x its level / 7, x1.5 for a trainer), never on the receiver's level, so a team whose best Pokémon is L30+ gets ~100-190 per fight from the
grass near Saffron (L17-22) while a trainer there pays 900-2,300: a watched run's balancing grind() took 13 wild fights for ONE level on two Pokémon, and the gap it was closing
(L24 → L35) is ~25,000 experience. A trainer is a one-off (the Poké Mart has no rematch; the VS Seeker does), so the question is which road still has some left."""
from knowledge.trainer_xp_data import AREA_TRAINER_XP

# the road areas the nudge may name (dungeons carry a story boss — Silph Co.'s rival, the Hideout's Giovanni — and have their own quest), with the badges that open them
ROADS: dict[str, int] = {
    "Routes 6-8, Saffron, Vermilion": 3, "Routes 9-10": 2, "Routes 24-25": 1,
    "Routes 11-15, Fuchsia": 3, "Routes 16-18, Celadon (Cycling Road)": 4, "Routes 19-21": 5,
}
BIKE_ROADS = {"Routes 16-18, Celadon (Cycling Road)"}      # the biggest pool is past Route 16's gate house, whose guard turns a walker back: the Bicycle opens it
WILD_GRASS_EXP = (100, 190)          # a wild fight on the L17-22 grass near Saffron / Celadon (measured: 74 over a whole run, 185 on Route 7)
MIN_TRAINERS = 4                     # fewer left is not worth a trip
MIN_AVG_EXP = 600                    # …and a road whose trainers pay less than this is wild-grass money


def remaining(area: str, done) -> tuple[int, int, int]:
    """(trainers left, experience they pay, the highest level among them) in `area`; `done(flag) -> bool` says whether a trainer is beaten."""
    left = [(e, lv) for flag, e, lv in AREA_TRAINER_XP.get(area, ()) if not done(flag)]
    return len(left), sum(e for e, _lv in left), max((lv for _e, lv in left), default=0)


def best_roads(top: int, badges: int, done, limit: int = 2) -> list[tuple[str, int, int]]:
    """[(area, trainers left, experience left)] — the roads open to this team whose remaining trainers still pay (avg >= MIN_AVG_EXP) and are no more than 6 levels above `top` nor
    more than 12 below it, biggest pool first."""
    out = []
    for area, need_badges in ROADS.items():
        if badges < need_badges:
            continue
        n, exp, hi = remaining(area, done)
        if n >= MIN_TRAINERS and exp / n >= MIN_AVG_EXP and top - 12 <= hi <= top + 6:
            out.append((area, n, exp))
    return sorted(out, key=lambda r: -r[2])[:limit]


def hint(top: int, badges: int, done, has_bike: bool = True) -> str:
    """One line for the readiness block / the not-ready messages: train on TRAINERS (quest('sweep …')), with the numbers; '' when no road qualifies. Without the Bicycle the Cycling Road
    is named as the thing to GET FIRST (its sweep cannot get past the gate house), not as a sweep to run."""
    roads = best_roads(top, badges, done)
    if not roads:
        return ""

    def line(a, n, e):
        k = f"{n} trainers left, ~{round(e, -3) // 1000}k exp"
        if a in BIKE_ROADS and not has_bike:
            return f"quest('bike') FIRST (the Fan Club voucher in Vermilion, then the Cerulean Bike Shop) — it opens {a}: {k}, then quest('sweep {a}')"
        return f"quest('sweep {a}') — {k}"
    where = "; ".join(line(*r) for r in roads)
    return (f"trainers pay far more than grass here (one win ~600-2,300 exp vs ~{WILD_GRASS_EXP[0]}-{WILD_GRASS_EXP[1]} for a wild fight, and they pay money): {where}. "
            "Lead with the laggard and switch on turn 1 so it shares the XP")
