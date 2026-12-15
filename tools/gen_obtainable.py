#!/usr/bin/env python3
"""Generate knowledge/obtainable.py from a pret/pokefirered checkout: how many National Pokédex species one LeafGreen save can register without trading with another game.

Usage: python tools/gen_obtainable.py [path-to-pokefirered] > knowledge/obtainable.py

Sources: the LeafGreen wild tables (the first Altering Cave set only: the others need Mystery Gift), the Pokémon the map scripts give or set up (event tickets excluded), the in-game
NPC trades, one roaming beast, the evolutions LeafGreen can run (level, stone, friendship — it has no clock, so no day / night ones — and no trades) and Day Care eggs (with Ditto;
Azurill and Wynaut need the incenses, which lie in the Lost Cave). One save takes one starter, one Mt. Moon fossil, one Fighting Dojo Pokémon, one beast and one gift Eevee.

The count is given in steps, each adding one thing to the step before: what catching, gifts, NPC trades, stones and levels give ("plain"); then the Togepi egg; then friendship
evolutions; then breeding. NO_TRADE lists every species some choice can register without a trade, and ONE_PER_SAVE_LINES the choices of which a save holds only one.
"""
import itertools
import json
import os
import re
import sys

STARTERS = ("BULBASAUR", "CHARMANDER", "SQUIRTLE")
FOSSILS = ("OMANYTE", "KABUTO")              # Mt. Moon gives one (Old Amber is separate)
DOJO = ("HITMONLEE", "HITMONCHAN")
BEASTS = ("RAIKOU", "ENTEI", "SUICUNE")      # the roamer: which one depends on the starter
EEVEELUTIONS = ("VAPOREON", "JOLTEON", "FLAREON")
UNCATCHABLE_SCRIPTS = ("PokemonTower_6F",)   # the Marowak ghost dodges every ball
STEPS = ("plain", "egg", "friendship", "breeding")


def leafgreen_only(text: str) -> str:
    """A script with its FireRed-only branches removed."""
    out, stack = [], []
    for line in text.splitlines():
        s = line.strip()
        if s.startswith(".ifdef "):
            stack.append(s.split()[1] != "FIRERED")
        elif s.startswith(".ifndef "):
            stack.append(s.split()[1] == "FIRERED")
        elif s == ".else" and stack:
            stack[-1] = not stack[-1]
        elif s == ".endif" and stack:
            stack.pop()
        elif all(stack):
            out.append(line)
    return "\n".join(out)


def read(pf: str, path: str) -> str:
    with open(f"{pf}/{path}") as f:
        return f.read()


def wild_species(pf: str) -> set:
    seen, out = set(), set()
    for e in json.loads(read(pf, "src/data/wild_encounters.json"))["wild_encounter_groups"][0]["encounters"]:
        if not e["base_label"].endswith("LeafGreen") or e["map"] in seen:
            continue
        seen.add(e["map"])
        for field, table in e.items():
            if field.endswith("_mons"):
                out |= {m["species"].replace("SPECIES_", "") for m in table["mons"]}
    return out


def scripted_species(pf: str) -> set:
    """Gifts and static battles of the map scripts (the starter and the choices are added by the caller; `seteventmon` needs an event ticket)."""
    out = set()
    for name in sorted(os.listdir(f"{pf}/data/maps")):
        path = f"data/maps/{name}/scripts.inc"
        if name in UNCATCHABLE_SCRIPTS or not os.path.exists(f"{pf}/{path}"):
            continue
        text = leafgreen_only(read(pf, path))
        out |= set(re.findall(r"\b(?:givemon|giveegg|setwildbattle|setvar VAR_TEMP_1,) SPECIES_(\w+)", text))
    return out


def npc_trades(pf: str) -> dict:
    """{received: wanted} of the in-game trades, LeafGreen's branches."""
    out = {}
    for part in re.split(r"\[INGAME_TRADE_", read(pf, "src/data/ingame_trades.h"))[1:]:
        text = re.sub(r"#if defined\(FIRERED\).*?#elif defined\(LEAFGREEN\)(.*?)#endif", r"\1", part, flags=re.S)
        got, want = re.search(r"\.species = SPECIES_(\w+)", text), re.search(r"\.requestedSpecies = SPECIES_(\w+)", text)
        if got and want:
            out[got.group(1)] = want.group(1)
    return out


def evolution_table(pf: str) -> list:
    """[(from, method, to)]."""
    out = []
    for part in re.split(r"\[SPECIES_", read(pf, "src/data/pokemon/evolution.h"))[1:]:
        pre = part.split("]", 1)[0]
        out += [(pre, method, dst) for method, dst in re.findall(r"\{\s*EVO_(\w+),\s*\w+,\s*SPECIES_(\w+)\s*\}", part)]
    return out


def breedable(pf: str) -> set:
    """The species that can leave an egg at the Day Care (any egg group but Undiscovered; Ditto only as the other parent)."""
    out = set()
    for part in re.split(r"\n\s*\[SPECIES_", read(pf, "src/data/pokemon/species_info.h"))[1:]:
        name = part.split("]", 1)[0]
        groups = re.search(r"\.eggGroups\s*=\s*\{([^}]*)\}", part)
        if name != "DITTO" and groups and "UNDISCOVERED" not in groups.group(1):
            out.add(name)
    return out


def national_numbers(pf: str) -> dict:
    """{NAME: national dex number} from the pokedex.h enum."""
    body = read(pf, "include/constants/pokedex.h")
    names = re.findall(r"^\s*NATIONAL_DEX_(\w+),", body, re.M)
    return {n: i for i, n in enumerate(names)}                   # NATIONAL_DEX_NONE is 0


def closure(start: set, step: int, trades: dict, evolutions: list, can_breed: set, choices: tuple) -> set:
    """Everything that follows from `start` at STEPS[step]; `choices` = (starter, fossil, dojo, beast, eeveelution)."""
    starter, fossil, dojo, beast, eeveelution = choices
    breeding = step >= STEPS.index("breeding")
    got = set(start) | {starter, fossil, dojo, beast}
    methods = {"LEVEL", "LEVEL_ATK_GT_DEF", "LEVEL_ATK_LT_DEF", "LEVEL_ATK_EQ_DEF", "LEVEL_SILCOON", "LEVEL_CASCOON", "LEVEL_NINJASK", "ITEM"}
    if step >= STEPS.index("friendship"):
        methods.add("FRIENDSHIP")
    parent: dict[str, str] = {dst: pre for pre, _m, dst in evolutions}
    while True:
        before = len(got)
        got |= {recv for recv, want in trades.items() if want in got}
        for pre, method, dst in evolutions:
            if pre not in got or method not in methods:
                continue
            if pre == "EEVEE" and not breeding and dst != eeveelution:       # one Eevee becomes one of them
                continue
            got.add(dst)
        if breeding and "DITTO" in got:
            for sid in [s for s in got if s in can_breed]:
                egg = sid
                while egg in parent:
                    egg = parent[egg]
                got.add(egg)                                                  # the Incense species (Azurill, Wynaut) are the bases
                if egg == "NIDORAN_F":
                    got.add("NIDORAN_M")
        if len(got) == before:
            return got


def main():
    pf = os.path.expanduser(sys.argv[1] if len(sys.argv) > 1 else "~/Projects/pokefirered")
    national = national_numbers(pf)
    trades, evolutions, can_breed = npc_trades(pf), evolution_table(pf), breedable(pf)
    chosen = {*STARTERS, *FOSSILS, *DOJO, *BEASTS}
    base = (wild_species(pf) | scripted_species(pf)) - chosen - {"NONE"}
    best = {}
    for step, name in enumerate(STEPS):
        start = base - ({"TOGEPI"} if step < STEPS.index("egg") else set())
        sets = (closure(start, step, trades, evolutions, can_breed, c) for c in itertools.product(STARTERS, FOSSILS, DOJO, BEASTS, EEVEELUTIONS))
        best[name] = max(sets, key=lambda s: (len(s), sorted(national[x] for x in s)))

    print('"""How many National Pokédex species one LeafGreen save can register without trading with another game. GENERATED by tools/gen_obtainable.py from the pokefirered decomp — do not edit."""\n')
    print("# step -> the count, each step adding one thing to the one before it (one choice of starter / fossil / Dojo / beast taken at its best)")
    print(f"CEILING: dict[str, int] = {{{', '.join(f'{name!r}: {len(best[name])}' for name in STEPS)}}}".replace("'", '"'))
    everything = set().union(*(closure(base, len(STEPS) - 1, trades, evolutions, can_breed, c) for c in itertools.product(STARTERS, FOSSILS, DOJO, BEASTS, EEVEELUTIONS)))
    print(f"\n# every national number some choice registers without a trade\nNO_TRADE: frozenset[int] = frozenset({tuple(sorted(national[x] for x in everything))!r})")

    def line(first: str) -> tuple:
        members, grew = {first}, True
        while grew:
            new = {dst for pre, _m, dst in evolutions if pre in members}
            grew = not new <= members
            members |= new
        return tuple(sorted(national[x] for x in members if x in everything))

    print("\n# a save registers only ONE of each row's lines without a trade\nONE_PER_SAVE_LINES: tuple[tuple[tuple[int, ...], ...], ...] = (")
    for choice in (STARTERS, FOSSILS, BEASTS):
        print(f"    {tuple(line(c) for c in choice)!r},")
    print(")")
    print("\n# one of these natively, unless the Day Care bred the rest: a partner's extra does not count\n"
          f"DOJO: tuple[int, ...] = {tuple(national[x] for x in DOJO)!r}\n"
          f"EEVEE: int = {national['EEVEE']}\n"
          f"EEVEELUTIONS: tuple[int, ...] = {tuple(sorted(national[x] for x in EEVEELUTIONS))!r}")
    previous: set = set()
    for name in STEPS[1:]:
        previous = best[STEPS[STEPS.index(name) - 1]]
        added = sorted(national[x] for x in best[name] - previous)
        print(f"\n# national numbers only the {name} step adds\nADDED_BY_{name.upper()}: tuple[int, ...] = {tuple(added)!r}")


if __name__ == "__main__":
    main()
