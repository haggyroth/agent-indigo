"""The story's boss fights that are not Gym Leaders or the League — the rival at Silph Co. and Giovanni (Hideout and Silph Co.) (pure data, from the pokefirered decomp parties).

A fight with one of these used to start with whoever `travel_lead` had in front: the LOWEST-level Pokémon within 12 levels of the top, so an L26 Beedrill met the rival's L37 Pidgeot
(two of six watched Silph Co. fights ended on turn 1). `agent.skills.overworld._set_story_boss_lead` puts the best matchup in front before the trigger tile instead."""

# boss -> {the starter the RIVAL carries (it is the one that beats yours) or '' for a fixed team: [(species name, level)]}
BOSS_TEAMS: dict[str, dict[str, list[tuple[str, int]]]] = {
    "rival_silph": {
        "charmander": [("Pidgeot", 37), ("Exeggcute", 38), ("Gyarados", 35), ("Alakazam", 35), ("Charizard", 40)],
        "squirtle": [("Pidgeot", 37), ("Growlithe", 38), ("Exeggcute", 35), ("Alakazam", 35), ("Blastoise", 40)],
        "bulbasaur": [("Pidgeot", 37), ("Gyarados", 38), ("Growlithe", 35), ("Alakazam", 35), ("Venusaur", 40)],
    },
    "giovanni_hideout": {"": [("Onix", 25), ("Rhyhorn", 24), ("Kangaskhan", 29)]},
    "giovanni_silph": {"": [("Nidorino", 37), ("Kangaskhan", 35), ("Rhyhorn", 37), ("Nidoqueen", 41)]},
}

# the rival picks the starter that beats yours
RIVAL_OF = {"bulbasaur": "charmander", "charmander": "squirtle", "squirtle": "bulbasaur"}


def boss_team(boss: str, player_starter: str = "") -> list[tuple[str, int]]:
    """The boss's party [(species name, level)]; for a rival with a starter we cannot place, every starter's Pokémon at once (a blend is better than nothing). [] for an unknown boss."""
    variants = BOSS_TEAMS.get(boss)
    if not variants:
        return []
    if "" in variants:
        return list(variants[""])
    mine = str(player_starter or "").strip().lower()
    if RIVAL_OF.get(mine) in variants:
        return list(variants[RIVAL_OF[mine]])
    seen: dict[str, tuple[str, int]] = {}
    for team in variants.values():
        for name, lvl in team:
            seen.setdefault(name, (name, lvl))
    return list(seen.values())
