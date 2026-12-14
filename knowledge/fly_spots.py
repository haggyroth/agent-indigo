"""Where Fly lands in each town: (map, the tile the player arrives on, the town's Fly flag). Pure data (it used to live in agent/skills/hm.py, which made memory/journals.py import the agent layer, #475)."""

FLY_SPOTS = {
    "pallet town": ((3, 0), (4, 11), 0x890), "viridian city": ((3, 1), (4, 8), 0x891),
    "pewter city": ((3, 2), (4, 4), 0x892), "cerulean city": ((3, 3), (14, 3), 0x893),
    "lavender town": ((3, 4), (18, 6), 0x894), "vermilion city": ((3, 5), (14, 9), 0x895),
    "celadon city": ((3, 6), (11, 6), 0x896), "fuchsia city": ((3, 7), (12, 12), 0x897),
    "cinnabar island": ((3, 8), (4, 14), 0x898), "indigo plateau": ((3, 9), (2, 3), 0x899),
    "saffron city": ((3, 10), (14, 6), 0x89A),
}

# The tile a flight sets you down on, by town map (pokefirered src/data/heal_locations.json). (The second value of FLY_SPOTS is the cursor's place on the Fly MAP, not a tile.)
FLY_LANDINGS = {
    (3, 0): (6, 8), (3, 1): (26, 27), (3, 2): (17, 26), (3, 3): (22, 20), (3, 4): (6, 6), (3, 5): (15, 7), (3, 6): (48, 12), (3, 7): (25, 32), (3, 8): (14, 12), (3, 9): (11, 7), (3, 10): (24, 39),
}
