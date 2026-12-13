"""Nuzlocke rules as pure logic (no I/O; the harness glue is agent.nuzlocke, the run's memory memory.nuzlocke_ledger).

One catch per area (the game's own region-map sections, knowledge.nuzlocke_areas): the FIRST eligible wild Pokémon met there. Exceptions that use up no area: a species whose evolution line is
already caught (dupes clause), a shiny (shiny clause), and the one-off static Pokémon (Snorlax, the legendaries, the roamer), which are gifts of the story like any other gift."""
from dataclasses import dataclass

from knowledge.dex_sources import EVOLVES_FROM
from knowledge.gym_teams import TRAINER_TEAMS
from knowledge.leafgreen_data import GYM_ACE_LEVEL, GYMS
from knowledge.nuzlocke_areas import AREA_OF_MAP
from knowledge.run_modes import NuzlockeOptions

CHAMPION = "Gary"                            # TRAINER_TEAMS keys him once per starter: "Gary (Squirtle)" …
REVIVE_ITEMS = frozenset({24, 25, 45})        # Revive, Max Revive, Sacred Ash
BALL_ITEMS = frozenset({1, 2, 3, 4, 5})       # Master, Ultra, Great, Poké, Safari Ball


def area_of(map_key) -> str:
    """The area of the map (bank, id); an unmapped map is its own area."""
    bank, mid = tuple(map_key)[:2]
    return AREA_OF_MAP.get((bank, mid), f"map {bank}/{mid}")


def family(species_id: int) -> int:
    """The first form of the species' evolution line (itself when it does not evolve from anything)."""
    seen = set()
    while species_id in EVOLVES_FROM and species_id not in seen:
        seen.add(species_id)
        species_id = EVOLVES_FROM[species_id][0]
    return species_id


@dataclass(frozen=True)
class Call:
    """What the rules say about one wild Pokémon."""
    catch: bool          # may a ball be thrown?
    claims: bool         # does meeting it use up the area (record it now)?
    reason: str


def judge(area: str, pid: int, species_id: int, recorded: dict | None, owned_families, shiny: bool, static: bool, options: NuzlockeOptions) -> Call:
    """`recorded` is the area's encounter so far ({"pid", "species", "level"}) or None; `owned_families` the evolution lines already caught."""
    if recorded and recorded.get("pid") == pid:
        return Call(True, False, f"this IS {area}'s one encounter — you may catch it")
    if static:
        return Call(True, False, "a one-off static Pokémon: it uses up no area and may be caught")
    if shiny and options.shiny:
        return Call(True, False, "SHINY — the shiny clause allows the catch whatever the area's state")
    if recorded:
        return Call(False, False, f"{area}'s one encounter was already used ({recorded.get('species', '?')} L{recorded.get('level', '?')}) — no catching here")
    if options.dupes and family(species_id) in owned_families:
        return Call(False, False, f"dupes clause: you already caught this evolution line — no catch, and {area}'s encounter is still open")
    return Call(True, True, f"this is {area}'s FIRST encounter — your only catch here; fleeing or knocking it out spends it")


def level_cap(badges_bitmask: int) -> int:
    """The strongest level of the next Gym Leader still unbeaten (the Champion's ace after all eight)."""
    for gym in GYMS:
        if not badges_bitmask >> gym["badge_bit"] & 1:
            return GYM_ACE_LEVEL[gym["leader"]]
    return max(level for name, team in TRAINER_TEAMS.items() if name.startswith(CHAMPION) for _species, level, _moves in team)
