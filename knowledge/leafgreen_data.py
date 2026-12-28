from knowledge.move_effects import MOVE_FX      # generated data only (no I/O)

# Pure game data for Pokemon LeafGreen (FireRed/LeafGreen US v1.0).
# No I/O. Zero imports. Hand-written from the pret/pokefirered decomp (verified by tests/test_game_data.py when the
# decomp is checked out at ~/Projects/pokefirered); the generated tables (species_data, move_data, …) are in their own files.

# ── Gym-leader approach tiles ─────────────────────────────────────────────────
# Inside a gym, go_to is useless (you're already there) — the agent has to WALK
# UP to the Leader, who stands near the top. This maps a gym's (map_bank, map_id)
# to the tile just below the Leader: walk_to it and the Leader's line of sight
# starts the battle. Positions verified against the pokefirered decomp.
# (Populate more gyms as the agent reaches them.)
# Every Leader faces DOWN, so the approach tile is (leader x, leader y + 1) — coordinates from the decomp
# map.json object_events (tools: see data/maps/<Town>_Gym/map.json). Verified live: Pewter, Cerulean.
# The rest are from the decomp only; several gyms have a PUZZLE between the door and the Leader
# (Vermilion trash-can switches, Fuchsia invisible walls, Saffron teleport pads, Cinnabar quiz doors,
# Viridian spinners) that walk_to alone may not cross.
GYM_LEADER_APPROACH: dict[tuple[int, int], tuple[int, int]] = {
    (6, 2): (6, 6),      # Pewter Gym — Brock at (6,5)
    (7, 5): (8, 7),      # Cerulean Gym — Misty at (8,6)
    (9, 6): (5, 3),      # Vermilion Gym — Lt. Surge at (5,2)            (unverified; trash-can puzzle)
    (10, 16): (6, 5),    # Celadon Gym — Erika at (6,4)                  (unverified)
    (11, 3): (7, 14),    # Fuchsia Gym — Koga at (7,13)                  (unverified; invisible walls)
    (14, 3): (14, 12),   # Saffron Gym — Sabrina at (14,11)              (unverified; teleport pads)
    (12, 0): (5, 5),     # Cinnabar Gym — Blaine at (5,4)                (unverified; quiz doors)
    (5, 1): (2, 3),      # Viridian Gym — Giovanni at (2,2)              (unverified; spinner tiles)
}

# Gym-interior (map_bank, map_id) → Leader name. Lets the obs tell a gym you've
# ALREADY beaten apart from one you still owe, so it stops nudging challenge_leader()
# after a win (the agent looped in/out of Pewter Gym re-talking to Brock). Leader
# strings match GYMS[*]["leader"] / long_term gyms_beaten. Map ids from the
# pokefirered map_groups.json (same set as map_graph MAP_KIND == "gym").
# Level of each leader's strongest Pokémon (FireRed/LeafGreen), by leader name.
from knowledge.gym_advice import ace_levels   # noqa: E402  (levels come from the generated decomp parties — #211)

GYM_ACE_LEVEL: dict[str, int] = ace_levels()

GYM_MAP_LEADER: dict[tuple[int, int], str] = {
    (6, 2):  "Brock",      # Pewter City Gym
    (7, 5):  "Misty",      # Cerulean City Gym
    (9, 6):  "Lt. Surge",  # Vermilion City Gym
    (10, 16): "Erika",     # Celadon City Gym
    (11, 3): "Koga",       # Fuchsia City Gym
    (14, 3): "Sabrina",    # Saffron City Gym
    (12, 0): "Blaine",     # Cinnabar Island Gym
    (5, 1):  "Giovanni",   # Viridian City Gym
}

# ── Gyms ──────────────────────────────────────────────────────────────────────
# badge_bit: the bit index in the BADGES bitmask (0x02025968)
# bit 0=Brock, 1=Misty, 2=Surge, 3=Erika, 4=Koga, 5=Sabrina, 6=Blaine, 7=Giovanni

GYMS: list[dict] = [
    {
        "number": 1, "leader": "Brock", "city": "Pewter City",
        "type": "Rock", "badge": "Boulder Badge", "badge_bit": 0,
    },
    {
        "number": 2, "leader": "Misty", "city": "Cerulean City",
        "type": "Water", "badge": "Cascade Badge", "badge_bit": 1,
    },
    {
        "number": 3, "leader": "Lt. Surge", "city": "Vermilion City",
        "type": "Electric", "badge": "Thunder Badge", "badge_bit": 2,
    },
    {
        "number": 4, "leader": "Erika", "city": "Celadon City",
        "type": "Grass", "badge": "Rainbow Badge", "badge_bit": 3,
    },
    {
        "number": 5, "leader": "Koga", "city": "Fuchsia City",
        "type": "Poison", "badge": "Soul Badge", "badge_bit": 4,
    },
    {
        "number": 6, "leader": "Sabrina", "city": "Saffron City",
        "type": "Psychic", "badge": "Marsh Badge", "badge_bit": 5,
    },
    {
        "number": 7, "leader": "Blaine", "city": "Cinnabar Island",
        "type": "Fire", "badge": "Volcano Badge", "badge_bit": 6,
    },
    {
        "number": 8, "leader": "Giovanni", "city": "Viridian City",
        "type": "Ground", "badge": "Earth Badge", "badge_bit": 7,
    },
]

# ── Elite Four ────────────────────────────────────────────────────────────────

# Parties, ace levels and watch-outs come from knowledge.gym_advice (generated from the decomp), not from this file.
ELITE_FOUR: list[dict] = [
    {"trainer": "Lorelei", "type": "Ice"}, {"trainer": "Bruno", "type": "Fighting"},
    {"trainer": "Agatha", "type": "Ghost"}, {"trainer": "Lance", "type": "Dragon"},
]

# The Champion is a separate fight after Lance (not an Elite Four member).
CHAMPION: dict = {"trainer": "Gary", "type": "Mixed"}

# ── HM Requirements ───────────────────────────────────────────────────────────

HM_REQUIREMENTS: dict[str, dict] = {
    "Cut":      {"hm": "HM01", "required_for": "optional tree shortcuts",
                 "location": "S.S. Anne, Vermilion"},
    "Fly":      {"hm": "HM02", "required_for": "fast travel",
                 "location": "Route 16 house (need Cut)"},
    "Surf":     {"hm": "HM03", "required_for": "all water routes — required for Gym 7",
                 "location": "Safari Zone Secret House (end of the Safari Zone)"},
    "Strength": {"hm": "HM04", "required_for": "boulders in caves — required for Victory Road",
                 "location": "Safari Zone Warden (return his Gold Teeth)"},
    "Flash":    {"hm": "HM05", "required_for": "Rock Tunnel navigation (optional)",
                 "location": "Route 2 Oak's aide"},
}

# ── Milestones (closed vocabulary the LLM and auto-detect both use) ───────────

MILESTONES: tuple[str, ...] = (
    "starter_chosen", "delivered_oaks_parcel",
    "beat_brock", "got_cut", "beat_misty",
    "beat_surge", "got_flash", "cleared_rock_tunnel", "reached_lavender",
    "got_silph_scope", "rescued_mr_fuji", "got_poke_flute",
    "beat_erika", "beat_koga", "beat_sabrina", "beat_blaine", "beat_giovanni",
    "got_surf", "got_strength", "got_fly",
    "woke_snorlax_12", "woke_snorlax_16",
)

# Map badge bit index (0..7) → auto-emitted milestone name
BADGE_BIT_MILESTONE: dict[int, str] = {
    0: "beat_brock",    1: "beat_misty",   2: "beat_surge",  3: "beat_erika",
    4: "beat_koga",     5: "beat_sabrina", 6: "beat_blaine", 7: "beat_giovanni",
}


def badges_in_bitmask(badge_bits: int) -> list[tuple[int, str | None, str | None]]:
    """Decode a BADGES bitmask into (bit, gym_leader, milestone_name) for each
    set bit. leader/milestone are None if a bit is unmapped. Pure — no I/O."""
    out = []
    for bit in range(8):
        if badge_bits & (1 << bit):
            gym = next((g for g in GYMS if g["badge_bit"] == bit), None)
            out.append((bit, gym["leader"] if gym else None, BADGE_BIT_MILESTONE.get(bit)))
    return out

# ── Key Items ─────────────────────────────────────────────────────────────────

KEY_ITEMS: list[dict] = [
    {"item": "Silph Scope",  "location": "Celadon Rocket Hideout B4F",
     "required_for": "Pokémon Tower (Lavender) — reveals ghost Pokemon"},
    {"item": "Poke Flute",   "location": "Mr. Fuji, Lavender Town",
     "required_for": "Wake Snorlax blocking Routes 12 and 16"},
    {"item": "Lapras",       "location": "Silph Co. (free gift, L25)",
     "note": "Only one available. Excellent Surf + Ice Beam user."},
    {"item": "TM26 Earthquake",  "location": "Viridian Gym (Giovanni's reward)",
     "note": "Critical — Ground/Physical 100 power"},
    {"item": "TM13 Ice Beam",    "location": "Celadon Game Corner (4000 coins)",
     "note": "Critical — covers Dragon/Ground/Flying. Essential for Lance."},
    {"item": "TM24 Thunderbolt", "location": "Celadon Game Corner (4000 coins)"},
    {"item": "TM35 Flamethrower","location": "Celadon Game Corner (4000 coins)"},
    {"item": "TM29 Psychic",     "location": "Saffron City (man in house)"},
]

# ── Gen III damage category (CRITICAL — differs from Gen IV+) ─────────────────
# Determined by MOVE TYPE, not per-move.
# Physical types use Atk vs Def; Special types use SpAtk vs SpDef.

GEN3_CATEGORY: dict[str, str] = {
    "NOR": "Physical", "FIG": "Physical", "FLY": "Physical", "POI": "Physical",
    "GRD": "Physical", "ROC": "Physical", "BUG": "Physical", "GHO": "Physical",
    "STL": "Physical",
    "FIR": "Special",  "WAT": "Special",  "GRS": "Special",  "ELE": "Special",
    "ICE": "Special",  "PSY": "Special",  "DRG": "Special",  "DRK": "Special",
}

# Non-damaging status moves — deliberately conservative (every entry is
# certainly a status move, so the only risk of an incomplete list is a rare
# status move slipping through, never excluding a damaging move). Used to keep
# the battle "Best move" suggestion to moves that actually deal damage.
STATUS_MOVES: frozenset[str] = frozenset({
    "Growl", "Leer", "Tail Whip", "Roar", "Whirlwind", "Sing", "Supersonic",
    "Screech", "Metal Sound", "Sand-Attack", "Smokescreen", "Flash", "Kinesis",
    "Sweet Scent", "Growth", "Swords Dance", "Meditate", "Sharpen", "Harden",
    "Withdraw", "Defense Curl", "Barrier", "Acid Armor", "Iron Defense",
    "Amnesia", "Cotton Spore", "Agility", "Double Team", "Minimize",
    "Focus Energy", "Charge", "Stockpile", "Recover", "Soft-Boiled",
    "Milk Drink", "Rest", "Moonlight", "Morning Sun", "Synthesis", "Wish",
    "Ingrain", "Aromatherapy", "Heal Bell", "Light Screen", "Reflect",
    "Safeguard", "Mist", "Haze", "Substitute", "Belly Drum", "Endure",
    "Protect", "Detect", "Sleep Powder", "Poison Powder", "Stun Spore",
    "Spore", "Hypnosis", "Lovely Kiss", "Grass Whistle", "Thunder Wave",
    "Glare", "Poison Gas", "Toxic", "Will-O-Wisp", "Confuse Ray", "Sweet Kiss",
    "Swagger", "Flatter", "Attract", "Taunt", "Torment", "Disable", "Encore",
    "Spite", "Mean Look", "Spider Web", "Block", "Teleport", "Baton Pass",
    "Perish Song", "Destiny Bond", "Grudge", "Nightmare", "Scary Face",
    "Rain Dance", "Sunny Day", "Sandstorm", "Hail", "Charm", "FeatherDance",
    "Tickle", "Cosmic Power", "Bulk Up", "Calm Mind", "Dragon Dance",
    "Follow Me", "Helping Hand", "Yawn", "Odor Sleuth", "Foresight",
    "Psych Up", "Splash", "String Shot", "Poison Powder", "Sand Attack",
    # Non-damaging on use (drains/seeds/traps over time) — not a "best damage" pick.
    "Leech Seed", "Ingrain", "Curse", "Pain Split",
})

# Moves that inflict a MAJOR status condition (sleep / poison / paralysis / burn).
# A Pokémon can only carry ONE major status at a time, so using any of these on a
# target that's already statused just WASTES the turn (the agent spammed Sleep
# Powder on an already-asleep foe). Subset of STATUS_MOVES; used by the battle obs.
STATUS_INFLICTING_MOVES: frozenset[str] = frozenset({
    "Sleep Powder", "Spore", "Hypnosis", "Sing", "Lovely Kiss", "Grass Whistle",
    "Yawn", "Poison Powder", "Poison Gas", "Toxic", "Thunder Wave", "Stun Spore",
    "Glare", "Will-O-Wisp",
})

# Gen III base powers for damaging moves (used to rank the "Best move" hint by
# power × STAB × effectiveness). Status moves are absent (see STATUS_MOVES).
# Variable/multi-hit/level/fixed-damage moves use a representative effective
# value; damaging moves not listed fall back to a neutral default in the ranker.
MOVE_POWER: dict[str, int] = {
    # Normal
    "Tackle": 35, "Scratch": 40, "Pound": 40, "Constrict": 10, "Wrap": 15,
    "Bind": 15, "Quick Attack": 40, "Double-Edge": 120, "Body Slam": 85,
    "Hyper Beam": 150, "Return": 102, "Frustration": 102, "Slash": 70,
    "Swift": 60, "Pay Day": 40, "Headbutt": 70, "Skull Bash": 100,
    "Explosion": 250, "Self-Destruct": 200, "Snore": 40, "Tri Attack": 80,
    "Stomp": 65, "Cut": 50, "Strength": 80, "Rage": 20, "Fury Attack": 45,
    "Fury Swipes": 54, "Mega Kick": 120, "Mega Punch": 80,
    # Fighting
    "Karate Chop": 50, "Low Kick": 50, "Double Kick": 60, "Jump Kick": 70,
    "Hi Jump Kick": 85, "Rolling Kick": 60, "Seismic Toss": 60,
    "Submission": 80, "Superpower": 120, "Mach Punch": 40, "Cross Chop": 100,
    "Sky Uppercut": 85, "Focus Punch": 150, "Brick Break": 75, "Vital Throw": 70,
    "Rock Smash": 20,
    # Flying
    "Wing Attack": 60, "Fly": 70, "Peck": 35, "Drill Peck": 80,
    "Sky Attack": 140, "Aerial Ace": 60, "Gust": 40,
    # Poison
    "Poison Sting": 15, "Acid": 40, "Smog": 20, "Sludge": 65, "Sludge Bomb": 90,
    # Ground
    "Earthquake": 100, "Dig": 60, "Mud-Slap": 20, "Magnitude": 70,
    "Bone Club": 65, "Bonemerang": 100, "Bone Rush": 75, "Sand Tomb": 15,
    "Mud Shot": 55,
    # Rock
    "Rock Throw": 50, "Rock Slide": 75, "Rock Blast": 75, "Rollout": 30,
    "Ancient Power": 60,
    # Bug
    "Leech Life": 20, "Pin Missile": 40, "X-Scissor": 80, "Twineedle": 50,
    "Signal Beam": 75, "Silver Wind": 60,
    # Ghost
    "Night Shade": 60, "Shadow Ball": 80, "Astonish": 30, "Lick": 20,
    # Steel
    "Iron Tail": 100, "Metal Claw": 50, "Steel Wing": 70, "Meteor Mash": 100,
    "Magnet Bomb": 60,
    # Fire
    "Ember": 40, "Flamethrower": 95, "Fire Blast": 120, "Fire Spin": 15,
    "Fire Punch": 75, "Flame Wheel": 60, "Overheat": 140,
    # Water
    "Water Gun": 40, "Bubble": 20, "Bubble Beam": 65, "Surf": 95,
    "Hydro Pump": 120, "Water Pulse": 60, "Waterfall": 80, "Clamp": 35,
    "Whirlpool": 15, "Crabhammer": 90, "Brine": 65,
    # Grass
    "Vine Whip": 35, "Razor Leaf": 55, "Solar Beam": 120, "Mega Drain": 40,
    "Absorb": 20, "Giga Drain": 60, "Bullet Seed": 30, "Frenzy Plant": 150,
    # Electric
    "Thunderbolt": 95, "Thunder": 120, "Thundershock": 40, "Thunder Punch": 75,
    "Spark": 65, "Discharge": 80, "Volt Tackle": 120, "Shock Wave": 60,
    # Ice
    "Ice Beam": 95, "Blizzard": 120, "Ice Punch": 75, "Powder Snow": 40,
    "Aurora Beam": 65, "Icy Wind": 55,
    # Psychic
    "Psychic": 90, "Psybeam": 65, "Confusion": 50, "Psywave": 60,
    "Future Sight": 80, "Dream Eater": 100, "Extrasensory": 80,
    # Dragon
    "Dragon Rage": 50, "Dragon Breath": 60, "Outrage": 90, "Draco Meteor": 130,
    "Twister": 40,
    # Dark
    "Bite": 60, "Crunch": 80, "Faint Attack": 60, "Knock Off": 20,
    "Pursuit": 40, "Thief": 40,
}
MOVE_POWER_DEFAULT = 50  # neutral estimate for a damaging move with no listed power

# ── Move name → type code ─────────────────────────────────────────────────────
# Covers moves commonly seen in LeafGreen playthroughs.

MOVE_TYPE: dict[str, str] = {
    # Normal
    "Tackle": "NOR", "Scratch": "NOR", "Pound": "NOR", "Growl": "NOR",
    "Tail Whip": "NOR", "Leer": "NOR", "String Shot": "NOR", "Smokescreen": "NOR",
    "Sand Attack": "NOR", "Sweet Scent": "NOR", "Scary Face": "NOR",
    "Constrict": "NOR", "Harden": "NOR", "Withdraw": "NOR", "Minimize": "NOR",
    "Amnesia": "NOR", "Softboiled": "NOR", "Splash": "NOR", "Conversion": "NOR",
    "Wrap": "NOR", "Bind": "NOR", "Quick Attack": "NOR", "Double-Edge": "NOR",
    "Body Slam": "NOR", "Hyper Beam": "NOR", "Return": "NOR", "Frustration": "NOR",
    "Slash": "NOR", "Swift": "NOR", "Pay Day": "NOR", "Headbutt": "NOR",
    "Skull Bash": "NOR", "Explosion": "NOR", "Self-Destruct": "NOR",
    "Double Team": "NOR", "Supersonic": "NOR", "Screech": "NOR",
    "Attract": "NOR", "Protect": "NOR", "Endure": "NOR", "Snore": "NOR",
    "Rest": "PSY",  # Rest is Psychic type move
    "Metronome": "NOR", "Tri Attack": "NOR", "Sharpen": "NOR",
    "Recover": "NOR", "Haze": "ICE",  # Haze is Ice
    "Agility": "PSY",  # Agility is Psychic type
    "Barrier": "PSY",  # Barrier is Psychic type
    "Mimic": "NOR", "Bide": "NOR", "Rage": "NOR", "Disable": "NOR",
    "Lick": "GHO", "Stomp": "NOR", "Cut": "NOR", "Strength": "NOR",
    "Flash": "NOR", "Rock Smash": "FIG",
    # Fighting
    "Karate Chop": "FIG", "Low Kick": "FIG", "Double Kick": "FIG",
    "Jump Kick": "FIG", "Hi Jump Kick": "FIG", "Rolling Kick": "FIG",
    "Counter": "FIG", "Seismic Toss": "FIG", "Submission": "FIG",
    "Superpower": "FIG", "Mach Punch": "FIG", "Cross Chop": "FIG",
    "Sky Uppercut": "FIG", "Focus Punch": "FIG", "Brick Break": "FIG",
    "Vital Throw": "FIG",
    # Flying
    "Wing Attack": "FLY", "Fly": "FLY", "Peck": "FLY", "Drill Peck": "FLY",
    "Mirror Move": "FLY", "Sky Attack": "FLY", "Aerial Ace": "FLY",
    "Hurricane": "FLY", "Gust": "FLY",
    # Poison
    "Poison Sting": "POI", "Acid": "POI", "Smog": "POI", "Sludge": "POI",
    "Sludge Bomb": "POI", "Toxic": "POI", "Poison Powder": "POI",
    "Stun Spore": "GRS",  # Stun Spore is Grass type
    "Sleep Powder": "GRS",  # Sleep Powder is Grass type
    "Leech Seed": "GRS",
    # Ground
    "Earthquake": "GRD", "Fissure": "GRD", "Dig": "GRD", "Mud-Slap": "GRD",
    "Magnitude": "GRD", "Bone Club": "GRD", "Bonemerang": "GRD",
    "Bone Rush": "GRD", "Sand Tomb": "GRD", "Mud Shot": "GRD",
    # Rock
    "Rock Throw": "ROC", "Rock Slide": "ROC", "Rock Blast": "ROC",
    "Rollout": "ROC", "Defense Curl": "NOR", "Ancient Power": "ROC",
    "Sandstorm": "ROC",
    # Bug
    "Leech Life": "BUG", "Pin Missile": "BUG", "X-Scissor": "BUG",
    "Twineedle": "BUG", "Fury Attack": "NOR",  # Fury Attack is Normal
    "Fury Swipes": "NOR",
    "Signal Beam": "BUG", "Silver Wind": "BUG",
    # Ghost  (Lick is defined once above in the Normal-move block)
    "Night Shade": "GHO", "Confuse Ray": "GHO",
    "Shadow Ball": "GHO", "Astonish": "GHO", "Grudge": "GHO",
    "Destiny Bond": "GHO", "Curse": "GHO",
    # Steel
    "Iron Tail": "STL", "Metal Claw": "STL", "Steel Wing": "STL",
    "Meteor Mash": "STL", "Magnet Bomb": "STL",
    # Fire
    "Ember": "FIR", "Flamethrower": "FIR", "Fire Blast": "FIR",
    "Fire Spin": "FIR", "Fire Punch": "FIR", "Flame Wheel": "FIR",
    "Overheat": "FIR",
    # Water
    "Water Gun": "WAT", "Bubble": "WAT", "Bubble Beam": "WAT",
    "Surf": "WAT", "Hydro Pump": "WAT", "Water Pulse": "WAT",
    "Waterfall": "WAT", "Clamp": "WAT", "Whirlpool": "WAT",
    "Crabhammer": "WAT", "Brine": "WAT",
    # Grass
    "Vine Whip": "GRS", "Razor Leaf": "GRS", "Solar Beam": "GRS",
    "Mega Drain": "GRS", "Absorb": "GRS", "Giga Drain": "GRS",
    "Bullet Seed": "GRS", "Frenzy Plant": "GRS",
    # Electric
    "Thunderbolt": "ELE", "Thunder": "ELE", "Thundershock": "ELE",
    "Thunder Wave": "ELE", "Thunder Punch": "ELE", "Spark": "ELE",
    "Discharge": "ELE", "Volt Tackle": "ELE", "Shock Wave": "ELE",
    # Ice
    "Ice Beam": "ICE", "Blizzard": "ICE", "Ice Punch": "ICE",
    "Powder Snow": "ICE", "Aurora Beam": "ICE", "Icy Wind": "ICE",
    "Sheer Cold": "ICE", "Hail": "ICE",
    # Psychic
    "Psychic": "PSY", "Psybeam": "PSY", "Confusion": "PSY",
    "Psywave": "PSY", "Future Sight": "PSY", "Dream Eater": "PSY",
    "Hypnosis": "PSY", "Meditate": "PSY", "Kinesis": "PSY",
    "Calm Mind": "PSY", "Extrasensory": "PSY",
    # Dragon
    "Dragon Rage": "DRG", "Dragon Breath": "DRG", "Outrage": "DRG",
    "Draco Meteor": "DRG", "Twister": "DRG",
    # Dark
    "Bite": "DRK", "Crunch": "DRK", "Faint Attack": "DRK",
    "Knock Off": "DRK", "Pursuit": "DRK", "Thief": "DRK",
    "Torment": "DRK", "Taunt": "DRK", "Snatch": "DRK",
}

# ── All 151 Kanto Pokémon species → types ─────────────────────────────────────
# Tuple of 1 or 2 type codes. Used to rate move effectiveness vs live opponents.

POKEMON_TYPES: dict[str, tuple[str, ...]] = {
    "BULBASAUR": ("GRS", "POI"), "IVYSAUR": ("GRS", "POI"), "VENUSAUR": ("GRS", "POI"),
    "CHARMANDER": ("FIR",),      "CHARMELEON": ("FIR",),     "CHARIZARD": ("FIR", "FLY"),
    "SQUIRTLE": ("WAT",),        "WARTORTLE": ("WAT",),      "BLASTOISE": ("WAT",),
    "CATERPIE": ("BUG",),        "METAPOD": ("BUG",),        "BUTTERFREE": ("BUG", "FLY"),
    "WEEDLE": ("BUG", "POI"),    "KAKUNA": ("BUG", "POI"),   "BEEDRILL": ("BUG", "POI"),
    "PIDGEY": ("NOR", "FLY"),    "PIDGEOTTO": ("NOR", "FLY"), "PIDGEOT": ("NOR", "FLY"),
    "RATTATA": ("NOR",),         "RATICATE": ("NOR",),
    "SPEAROW": ("NOR", "FLY"),   "FEAROW": ("NOR", "FLY"),
    "EKANS": ("POI",),           "ARBOK": ("POI",),
    "PIKACHU": ("ELE",),         "RAICHU": ("ELE",),
    "SANDSHREW": ("GRD",),       "SANDSLASH": ("GRD",),
    "NIDORAN F": ("POI",),       "NIDORINA": ("POI",),       "NIDOQUEEN": ("POI", "GRD"),
    "NIDORAN M": ("POI",),       "NIDORINO": ("POI",),       "NIDOKING": ("POI", "GRD"),
    "NIDORAN-F": ("POI",),       "NIDORAN-M": ("POI",),      "FARFETCH'D": ("NOR", "FLY"),     # the spellings game.constants.SPECIES_NAMES gives (every lookup is by species_name.upper())
    "CLEFAIRY": ("NOR",),        "CLEFABLE": ("NOR",),
    "VULPIX": ("FIR",),          "NINETALES": ("FIR",),
    "JIGGLYPUFF": ("NOR",),      "WIGGLYTUFF": ("NOR",),
    "ZUBAT": ("POI", "FLY"),     "GOLBAT": ("POI", "FLY"),
    "ODDISH": ("GRS", "POI"),    "GLOOM": ("GRS", "POI"),    "VILEPLUME": ("GRS", "POI"),
    "PARAS": ("BUG", "GRS"),     "PARASECT": ("BUG", "GRS"),
    "VENONAT": ("BUG", "POI"),   "VENOMOTH": ("BUG", "POI"),
    "DIGLETT": ("GRD",),         "DUGTRIO": ("GRD",),
    "MEOWTH": ("NOR",),          "PERSIAN": ("NOR",),
    "PSYDUCK": ("WAT",),         "GOLDUCK": ("WAT",),
    "MANKEY": ("FIG",),          "PRIMEAPE": ("FIG",),
    "GROWLITHE": ("FIR",),       "ARCANINE": ("FIR",),
    "POLIWAG": ("WAT",),         "POLIWHIRL": ("WAT",),      "POLIWRATH": ("WAT", "FIG"),
    "ABRA": ("PSY",),            "KADABRA": ("PSY",),        "ALAKAZAM": ("PSY",),
    "MACHOP": ("FIG",),          "MACHOKE": ("FIG",),        "MACHAMP": ("FIG",),
    "BELLSPROUT": ("GRS", "POI"), "WEEPINBELL": ("GRS", "POI"), "VICTREEBEL": ("GRS", "POI"),
    "TENTACOOL": ("WAT", "POI"), "TENTACRUEL": ("WAT", "POI"),
    "GEODUDE": ("ROC", "GRD"),   "GRAVELER": ("ROC", "GRD"), "GOLEM": ("ROC", "GRD"),
    "PONYTA": ("FIR",),          "RAPIDASH": ("FIR",),
    "SLOWPOKE": ("WAT", "PSY"),  "SLOWBRO": ("WAT", "PSY"),
    "MAGNEMITE": ("ELE", "STL"), "MAGNETON": ("ELE", "STL"),
    "FARFETCHD": ("NOR", "FLY"), "DODUO": ("NOR", "FLY"),    "DODRIO": ("NOR", "FLY"),
    "SEEL": ("WAT",),            "DEWGONG": ("WAT", "ICE"),
    "GRIMER": ("POI",),          "MUK": ("POI",),
    "SHELLDER": ("WAT",),        "CLOYSTER": ("WAT", "ICE"),
    "GASTLY": ("GHO", "POI"),    "HAUNTER": ("GHO", "POI"),  "GENGAR": ("GHO", "POI"),
    "ONIX": ("ROC", "GRD"),
    "DROWZEE": ("PSY",),         "HYPNO": ("PSY",),
    "KRABBY": ("WAT",),          "KINGLER": ("WAT",),
    "VOLTORB": ("ELE",),         "ELECTRODE": ("ELE",),
    "EXEGGCUTE": ("GRS", "PSY"), "EXEGGUTOR": ("GRS", "PSY"),
    "CUBONE": ("GRD",),          "MAROWAK": ("GRD",),
    "HITMONLEE": ("FIG",),       "HITMONCHAN": ("FIG",),
    "LICKITUNG": ("NOR",),
    "KOFFING": ("POI",),         "WEEZING": ("POI",),
    "RHYHORN": ("GRD", "ROC"),   "RHYDON": ("GRD", "ROC"),
    "CHANSEY": ("NOR",),
    "TANGELA": ("GRS",),
    "KANGASKHAN": ("NOR",),
    "HORSEA": ("WAT",),          "SEADRA": ("WAT",),
    "GOLDEEN": ("WAT",),         "SEAKING": ("WAT",),
    "STARYU": ("WAT",),          "STARMIE": ("WAT", "PSY"),
    "MR. MIME": ("PSY",),        "MRMIME": ("PSY",),
    "SCYTHER": ("BUG", "FLY"),
    "JYNX": ("ICE", "PSY"),
    "ELECTABUZZ": ("ELE",),
    "MAGMAR": ("FIR",),
    "PINSIR": ("BUG",),
    "TAUROS": ("NOR",),
    "MAGIKARP": ("WAT",),        "GYARADOS": ("WAT", "FLY"),
    "LAPRAS": ("WAT", "ICE"),
    "DITTO": ("NOR",),
    "EEVEE": ("NOR",),           "VAPOREON": ("WAT",),
    "JOLTEON": ("ELE",),         "FLAREON": ("FIR",),
    "PORYGON": ("NOR",),
    "OMANYTE": ("ROC", "WAT"),   "OMASTAR": ("ROC", "WAT"),
    "KABUTO": ("ROC", "WAT"),    "KABUTOPS": ("ROC", "WAT"),
    "AERODACTYL": ("ROC", "FLY"),
    "SNORLAX": ("NOR",),
    "ARTICUNO": ("ICE", "FLY"),
    "ZAPDOS": ("ELE", "FLY"),
    "MOLTRES": ("FIR", "FLY"),
    "DRATINI": ("DRG",),         "DRAGONAIR": ("DRG",),      "DRAGONITE": ("DRG", "FLY"),
    "MEWTWO": ("PSY",),          "MEW": ("PSY",),
    # Johto (152-251), from the pokefirered decomp
    "CHIKORITA": ("GRS",), "BAYLEEF": ("GRS",), "MEGANIUM": ("GRS",), "CYNDAQUIL": ("FIR",),
    "QUILAVA": ("FIR",), "TYPHLOSION": ("FIR",), "TOTODILE": ("WAT",), "CROCONAW": ("WAT",),
    "FERALIGATR": ("WAT",), "SENTRET": ("NOR",), "FURRET": ("NOR",), "HOOTHOOT": ("NOR", "FLY"),
    "NOCTOWL": ("NOR", "FLY"), "LEDYBA": ("BUG", "FLY"), "LEDIAN": ("BUG", "FLY"), "SPINARAK": ("BUG", "POI"),
    "ARIADOS": ("BUG", "POI"), "CROBAT": ("POI", "FLY"), "CHINCHOU": ("WAT", "ELE"), "LANTURN": ("WAT", "ELE"),
    "PICHU": ("ELE",), "CLEFFA": ("NOR",), "IGGLYBUFF": ("NOR",), "TOGEPI": ("NOR",),
    "TOGETIC": ("NOR", "FLY"), "NATU": ("PSY", "FLY"), "XATU": ("PSY", "FLY"), "MAREEP": ("ELE",),
    "FLAAFFY": ("ELE",), "AMPHAROS": ("ELE",), "BELLOSSOM": ("GRS",), "MARILL": ("WAT",),
    "AZUMARILL": ("WAT",), "SUDOWOODO": ("ROC",), "POLITOED": ("WAT",), "HOPPIP": ("GRS", "FLY"),
    "SKIPLOOM": ("GRS", "FLY"), "JUMPLUFF": ("GRS", "FLY"), "AIPOM": ("NOR",), "SUNKERN": ("GRS",),
    "SUNFLORA": ("GRS",), "YANMA": ("BUG", "FLY"), "WOOPER": ("WAT", "GRD"), "QUAGSIRE": ("WAT", "GRD"),
    "ESPEON": ("PSY",), "UMBREON": ("DRK",), "MURKROW": ("DRK", "FLY"), "SLOWKING": ("WAT", "PSY"),
    "MISDREAVUS": ("GHO",), "UNOWN": ("PSY",), "WOBBUFFET": ("PSY",), "GIRAFARIG": ("NOR", "PSY"),
    "PINECO": ("BUG",), "FORRETRESS": ("BUG", "STL"), "DUNSPARCE": ("NOR",), "GLIGAR": ("GRD", "FLY"),
    "STEELIX": ("STL", "GRD"), "SNUBBULL": ("NOR",), "GRANBULL": ("NOR",), "QWILFISH": ("WAT", "POI"),
    "SCIZOR": ("BUG", "STL"), "SHUCKLE": ("BUG", "ROC"), "HERACROSS": ("BUG", "FIG"), "SNEASEL": ("DRK", "ICE"),
    "TEDDIURSA": ("NOR",), "URSARING": ("NOR",), "SLUGMA": ("FIR",), "MAGCARGO": ("FIR", "ROC"),
    "SWINUB": ("ICE", "GRD"), "PILOSWINE": ("ICE", "GRD"), "CORSOLA": ("WAT", "ROC"), "REMORAID": ("WAT",),
    "OCTILLERY": ("WAT",), "DELIBIRD": ("ICE", "FLY"), "MANTINE": ("WAT", "FLY"), "SKARMORY": ("STL", "FLY"),
    "HOUNDOUR": ("DRK", "FIR"), "HOUNDOOM": ("DRK", "FIR"), "KINGDRA": ("WAT", "DRG"), "PHANPY": ("GRD",),
    "DONPHAN": ("GRD",), "PORYGON2": ("NOR",), "STANTLER": ("NOR",), "SMEARGLE": ("NOR",),
    "TYROGUE": ("FIG",), "HITMONTOP": ("FIG",), "SMOOCHUM": ("ICE", "PSY"), "ELEKID": ("ELE",),
    "MAGBY": ("FIR",), "MILTANK": ("NOR",), "BLISSEY": ("NOR",), "RAIKOU": ("ELE",),
    "ENTEI": ("FIR",), "SUICUNE": ("WAT",), "LARVITAR": ("ROC", "GRD"), "PUPITAR": ("ROC", "GRD"),
    "TYRANITAR": ("ROC", "DRK"), "LUGIA": ("PSY", "FLY"), "HO-OH": ("FIR", "FLY"), "CELEBI": ("PSY", "GRS"),
}


# ── Complete move coverage (generated) ────────────────────────────────────────
# The curated tables above miss many real moves (Thunder Shock, Horn Attack, Take Down, Facade...).
# A missing move used to read as "no power" → treated as a status move. Fill every gap from the
# generated decomp table; the hand-tuned values above always win. Power 1 in the decomp means a
# fixed-damage move (Seismic Toss, Dragon Rage, Sonic Boom...) — rank it as a modest 40.
def _merge_generated_moves() -> None:
    global STATUS_MOVES
    from knowledge.move_data import MOVE_DATA
    extra_status = set()
    for _name, (_pw, _typ, _pp) in MOVE_DATA.items():
        MOVE_TYPE.setdefault(_name, _typ)
        if _pw > 0:
            MOVE_POWER.setdefault(_name, 40 if _pw == 1 else _pw)
        elif _name not in MOVE_POWER:
            extra_status.add(_name)
    STATUS_MOVES = frozenset(STATUS_MOVES | extra_status)


_merge_generated_moves()

# Moves that faint their own user. They out-power everything (200/250) so a plain "highest power" pick
# chooses them every time — and the user then gains no XP and has to be revived (the 2026-11-14 Geodude
# training loop). Never pick one while any other damaging move can hurt the foe.
SUICIDE_MOVES = frozenset(_n for _n, _fx in MOVE_FX.items() if _fx[0] == "EXPLOSION")      # Self-Destruct, Explosion (from the decomp effect table)
