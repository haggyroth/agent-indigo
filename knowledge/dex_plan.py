"""Pokédex completion plan (pure; no I/O): which Kanto species are missing and where each one comes from.

Sources, in the order they are worth chasing: WILD (knowledge.wild_locations: the easiest spot), EVOLUTION (the pre-evolution is already caught — level, stone, trade), an IN-GAME TRADE
(the NPC's wanted species is owned), then the one-off sources — gifts, fossils, Game Corner prizes, static legends — curated below (each line verified against a `givemon` /
`setvar VAR_TEMP_1, SPECIES_*` in the decomp). Nothing here reads the game: pass the set of owned species ids (read_dex_owned_ids)."""
from game.constants import SPECIES_NAMES
from knowledge.dex_sources import EVOLVES_FROM, TRADES
from knowledge.national_sources import NATIONAL_EVOLUTIONS, NATIONAL_WILD
from knowledge.navigation import MAP_NAMES
from knowledge.obtainable import CEILING, DOJO, EEVEE, EEVEELUTIONS, NO_TRADE, ONE_PER_SAVE_LINES
from knowledge.partner_stock import ONE_PER_SAVE, STOCK
from knowledge.wild_locations import MAP_LABELS, WILD_LOCATIONS

KANTO = 151
# species id -> (source, quest key that does it or "")
SPECIAL: dict[int, tuple[str, str]] = {
    1: ("starter: one of the three Oak offers at the start", ""), 4: ("starter: one of the three Oak offers at the start", ""),
    7: ("starter: one of the three Oak offers at the start", ""),
    35: ("Game Corner prize (Celadon, coins)", ""), 63: ("Game Corner prize (Celadon, coins)", ""), 127: ("Game Corner prize (Celadon, coins)", ""),
    137: ("Game Corner prize (Celadon, coins)", ""), 147: ("Game Corner prize (Celadon, coins)", ""),
    101: ("Power Plant: the static Electrodes (L34, one-shot — weaken without fainting, then a ball; the only wild ones are in Cerulean Cave at L58+)", "zapdos"),
    106: ("Saffron Dojo: after Master Koichi, choose ONE of Hitmonlee / Hitmonchan", "hitmon"), 107: ("Saffron Dojo: after Master Koichi, choose ONE of Hitmonlee / Hitmonchan", "hitmon"),
    129: ("Route 4 Pokémon Center salesman for ¥500 (or fishing)", "magikarp"),
    131: ("Silph Co. 7F: the worker gives a Lapras once the Rockets are gone", "silph_co"),
    133: ("gift: the Pokéball in Celadon Mansion's roof room", "eevee"),
    138: ("fossil: Helix Fossil (Mt. Moon B2F) revived at the Cinnabar Pokémon Lab", "mt_moon_fossil"),
    140: ("fossil: Dome Fossil (Mt. Moon B2F) revived at the Cinnabar Pokémon Lab", "mt_moon_fossil"),
    142: ("fossil: Old Amber (Pewter Museum) revived at the Cinnabar Pokémon Lab", "old_amber"),
    143: ("a sleeping Snorlax on Route 12 / Route 16 (needs the Poké Flute)", "snorlax"),
    144: ("Seafoam Islands B4F (legendary: Surf + Strength boulders, then it appears once — catch it)", "articuno"),
    145: ("Power Plant (legendary: Surf, then it appears once — catch it)", "zapdos"), 146: ("Mt. Ember on Sevii (legendary)", ""),
    150: ("Cerulean Cave B1F (legendary; after the Network Machine)", ""),
}

# A save takes ONE of each of these: owning any member of the group (or its line) means the other choices can only come from the trade partner.
CHOICE_GROUPS: tuple[tuple[int, ...], ...] = (
    (1, 2, 3, 4, 5, 6, 7, 8, 9),            # the starters and their evolutions
    (106, 107),                             # the Fighting Dojo's one
    (138, 139, 140, 141),                   # the one Mt. Moon fossil
    (133, 134, 135, 136),                   # the one gift Eevee
)
MEW = 151


def choice_spent(sid: int, owned) -> bool:
    """Species `sid` was a one-per-save choice that has already been made (another member of its group is owned)."""
    return sid in ONE_PER_SAVE and any(sid in g and any(m in owned for m in g) for g in CHOICE_GROUPS)


def name(sid: int) -> str:
    return SPECIES_NAMES.get(sid, f"#{sid}").title()


ROD_QUEST = {"old rod": "old_rod", "good rod": "good_rod", "super rod": "super_rod"}      # a spot that needs a rod: the quest that gets it


def _wild_row(sid: int):
    rows = WILD_LOCATIONS.get(sid) or []
    return min(rows, key=lambda r: (r[3], r[4])) if rows else None


def wild_spot(sid: int):
    """'Route 24 (grass L8-12)' for the lowest-level wild spot of species `sid`, or None. A fishing spot names the rod it needs ('Route 12 (super rod L15-35)')."""
    row = _wild_row(sid)
    if row is None:
        return None
    bank, mid, method, lo, hi = row
    where = MAP_NAMES.get((bank, mid)) or MAP_LABELS.get((bank, mid)) or f"map {bank}/{mid}"
    return f"{where} ({method} L{lo}" + (f"-{hi}" if hi != lo else "") + ")"


def sources(sid: int, owned) -> list:
    """[(priority, text, quest)] for species `sid` — lower priority = easier now. Empty when the data knows no source."""
    out = []
    if (spot := wild_spot(sid)):
        out.append((0, f"wild: {spot}", ROD_QUEST.get(_wild_row(sid)[2], "")))
    if sid in EVOLVES_FROM:
        pre, how = EVOLVES_FROM[sid]
        out.append((1 if pre in owned else 4, f"evolve {name(pre)} ({how})" + ("" if pre in owned else " — catch it first"), ""))
    if sid in TRADES:
        want, place = TRADES[sid]
        out.append((2 if want in owned else 5, f"trade {name(want)} at {place}" + ("" if want in owned else " (you need one first)"), ""))
    if sid in SPECIAL and not choice_spent(sid, owned):
        text, quest = SPECIAL[sid]
        out.append((3, text, quest))
    if sid in STOCK:
        out.append((6, f"the trade partner has one: link_trade('{name(sid)}', give=<a spare>)", ""))
    return sorted(out)


def _level(sid: int) -> int:
    rows = WILD_LOCATIONS.get(sid) or []
    return min((r[3] for r in rows), default=0)


def missing(owned) -> list:
    return [s for s in range(1, KANTO + 1) if s not in owned]


def next_targets(owned, limit: int = 4) -> list:
    """[(species id, best source text, quest key)] — the easiest missing species to get next (evolutions of what you have and wild catches first)."""
    ranked = []
    for sid in missing(owned):
        src = sources(sid, owned)
        if src:
            ranked.append((src[0][0], _level(sid) if src[0][0] == 0 else 0, sid, src[0][1], src[0][2]))
    ranked.sort()                                                  # easiest source first; among wild catches the lowest-level spot first
    return [(sid, text, quest) for _p, _lv, sid, text, quest in ranked[:limit]]


def dex_line(owned, limit: int = 4) -> str:
    """One report line: the count and the easiest next catches with where / how. '' when the dex is full."""
    left = missing(owned)
    if not left:
        return "DEX: all 151 Kanto species caught."
    nxt = next_targets(owned, limit)
    tail = "; ".join(f"{name(s)} — {text}" + (f" [quest('{q}')]" if q else "") for s, text, q in nxt)
    return f"DEX: {len(owned)}/{KANTO} caught. Easiest next: {tail}." if nxt else f"DEX: {len(owned)}/{KANTO} caught."


# ── the dex view (#362) ──────────────────────────────────────────────────────────────────────────

REACH_NOW, REACH_AFTER, REACH_TRADE = "reachable now", "after another catch", "needs a trade partner"


def reach(sid: int, owned) -> tuple[str, str, str]:
    """(reachability, best source text, quest key) of a MISSING species. A trade evolution (Kadabra -> Alakazam), a version exclusive, a one-per-save choice already made and Mew
    need the trade partner (knowledge.partner_stock)."""
    src = sources(sid, owned)
    prio, text, quest = src[0]
    trade_evo = sid in EVOLVES_FROM and "trade" in EVOLVES_FROM[sid][1] and not any(p in (0, 3) for p, _t, _q in src)
    if prio == 6 or trade_evo:
        return REACH_TRADE, ("evolve " + name(EVOLVES_FROM[sid][0]) + " by trade" if trade_evo else text), quest
    return (REACH_NOW if prio <= 3 else REACH_AFTER), text, quest


def dex_view(owned, seen: int = 0, per_group: int = 12) -> str:
    """The Kanto Pokédex as a view: caught / seen / missing, and every missing species grouped by whether it can be had here, after another catch, or only with a trade partner —
    each with its best source. Information for the model, which decides what to chase."""
    left = missing(owned)
    if not left:
        return f"POKÉDEX: all {KANTO} Kanto species caught."
    groups: dict[str, list] = {REACH_NOW: [], REACH_AFTER: [], REACH_TRADE: []}
    for sid in left:
        how, text, quest = reach(sid, owned)
        groups[how].append((sid, text, quest))
    reachable = len(groups[REACH_NOW]) + len(groups[REACH_AFTER])
    out = [f"POKÉDEX (Kanto): {len(owned)}/{KANTO} caught, {seen} seen, {len(left)} missing — {reachable} can be had in this game without a partner "
           f"({len(groups[REACH_NOW])} now, {len(groups[REACH_AFTER])} after another catch), {len(groups[REACH_TRADE])} need a trade partner."]
    for how in (REACH_NOW, REACH_AFTER, REACH_TRADE):
        rows = groups[how]
        if not rows:
            continue
        out.append(f"{how.upper()} ({len(rows)}):")
        for sid, text, quest in rows[:per_group]:
            out.append(f"  {name(sid)} — {text}" + (f" [quest('{quest}')]" if quest else ""))
        if len(rows) > per_group:
            out.append(f"  … and {len(rows) - per_group} more")
    return "\n".join(out)


# ── beyond Kanto: the National Pokédex (#357) ────────────────────────────────────────────────────
NATIONAL_TARGET = 171                              # the set's "Gotta Catch 'em All"
_WILD_NOTES = {201: ", once the Tanoby Key puzzle is solved"}
_NATIONAL_GIFTS = {175: "gift: the egg from the man in Five Island's Water Labyrinth (lead with a Pokémon at full friendship, then walk it open)"}


def _obtainable() -> frozenset:
    """The Johto species this cartridge can produce without a trade: wild, given, or evolved from something that can be had here (Kanto counts as had)."""
    got = set(NATIONAL_WILD) | set(_NATIONAL_GIFTS)
    for _ in range(3):
        got |= {s for s, (pre, how) in NATIONAL_EVOLUTIONS.items() if "trade" not in how and (pre <= KANTO or pre in got)}
    return frozenset(got)


OBTAINABLE_JOHTO = _obtainable()


def national_source(sid: int, owned) -> tuple[int, int, str] | None:
    """(priority, level, text) for Johto species `sid`: its lowest-level wild spot on the Sevii Islands, else the gift or what evolves into it; None when this cartridge cannot produce it."""
    rows = NATIONAL_WILD.get(sid)
    if rows:
        bank, mid, method, lo, hi = min(rows, key=lambda r: (r[3], r[4]))
        where = MAP_NAMES.get((bank, mid)) or f"map {bank}/{mid}"
        return 0, lo, f"wild: {where} ({method} L{lo}" + (f"-{hi}" if hi != lo else "") + ")" + _WILD_NOTES.get(sid, "")
    if sid in _NATIONAL_GIFTS:
        return 3, 0, _NATIONAL_GIFTS[sid]
    if sid in NATIONAL_EVOLUTIONS and sid in OBTAINABLE_JOHTO:
        pre, how = NATIONAL_EVOLUTIONS[sid]
        return (1 if pre in owned else 4), 0, f"evolve {name(pre)} ({how})" + ("" if pre in owned else " — get it first")
    return None


def national_targets(owned, limit: int = 4) -> list:
    """[(species id, source text)] — the easiest species beyond Kanto still to get without a trade, wild catches and evolutions of what you have first."""
    ranked = sorted((src[0], src[1], sid, src[2]) for sid in OBTAINABLE_JOHTO if sid not in owned and (src := national_source(sid, owned)))
    return [(sid, text) for _p, _lv, sid, text in ranked[:limit]]


def trade_free_count(owned, delivered=()) -> int:
    """How many of the `owned` national numbers count for "Gotta Catch 'em All": species this cartridge can register without trading with another game (knowledge.obtainable),
    one line per one-per-save choice. `delivered` is what link_trade brought in (the dex does not record that): a partner's Hitmon or Eevee does not add a second one."""
    got = set(owned) & NO_TRADE
    for lines in ONE_PER_SAVE_LINES:
        held = [set(line) & got for line in lines]
        got -= set().union(*lines) - max(held, key=len)
    for brought, family in ((set(DOJO), DOJO), ({EEVEE}, EEVEELUTIONS)):
        if brought & set(delivered):
            got -= set(sorted(got & set(family))[1:])
    return len(got)


def trade_free_line(owned, delivered=()) -> str:
    """The honest count beside the 171 goal: what counts without a trade, and why the harness cannot finish it."""
    return (f"'Gotta Catch 'em All' counts only species had without trading: {trade_free_count(owned, delivered)}/{CEILING['breeding']}. It needs every one, "
            f"Day Care breeding included, and there is no script for that ({CEILING['plain']} are reachable without it), so it does not hold up the run.")


def national_line(owned, limit: int = 4) -> str:
    """One report line towards the 171: `owned` is every national number caught. '' once the target is met."""
    if len(owned) >= NATIONAL_TARGET:
        return ""
    tail = "; ".join(f"{name(s)} — {text}" for s, text in national_targets(owned, limit))
    return f"NATIONAL DEX: {len(owned)}/{NATIONAL_TARGET} caught. Beyond Kanto, easiest next: {tail}." if tail else f"NATIONAL DEX: {len(owned)}/{NATIONAL_TARGET} caught."


def national_view(owned, per_group: int = 12, delivered=()) -> str:
    """The part of quest('dex') past Kanto (once the National Pokédex is had): the count towards 171 and where each missing Johto species comes from."""
    rows = national_targets(owned, limit=len(OBTAINABLE_JOHTO))
    out = [f"NATIONAL POKÉDEX: {len(owned)}/{NATIONAL_TARGET} caught ({max(0, NATIONAL_TARGET - len(owned))} to go)."]
    if rows:
        out.append(f"BEYOND KANTO, no trade needed ({len(rows)}):")
        out += [f"  {name(sid)} — {text}" for sid, text in rows[:per_group]]
        if len(rows) > per_group:
            out.append(f"  … and {len(rows) - per_group} more")
    out.append(trade_free_line(owned, delivered))
    return "\n".join(out)
