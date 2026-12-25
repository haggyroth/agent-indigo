from __future__ import annotations
from game.state import GameState
from knowledge.map_dims import MAP_DIMS
from knowledge.map_graph_data import MAP_KIND, MAP_WARPS

MAP_NAMES: dict[tuple[int, int], str] = {
    # Group 3 — Towns and Routes
    (3, 0):  "Pallet Town",
    (3, 1):  "Viridian City",
    (3, 2):  "Pewter City",
    (3, 3):  "Cerulean City",
    (3, 4):  "Lavender Town",
    (3, 5):  "Vermilion City",
    (3, 6):  "Celadon City",
    (3, 7):  "Fuchsia City",
    (3, 8):  "Cinnabar Island",
    (3, 9):  "Indigo Plateau",
    (3, 10): "Saffron City",
    (3, 12): "One Island",                       # the Sevii towns: the sea is between them, go_to takes the Seagallop
    (3, 13): "Two Island",
    (3, 14): "Three Island",
    (3, 15): "Four Island",
    (3, 16): "Five Island",
    (3, 17): "Seven Island",
    (3, 18): "Six Island",
    (3, 19): "Route 1",
    (3, 20): "Route 2",
    (3, 21): "Route 3",
    (3, 22): "Route 4",
    (3, 23): "Route 5",
    (3, 24): "Route 6",
    (3, 25): "Route 7",
    (3, 26): "Route 8",
    (3, 27): "Route 9",
    (3, 28): "Route 10",
    (3, 29): "Route 11",
    (3, 30): "Route 12",
    (3, 31): "Route 13",
    (3, 32): "Route 14",
    (3, 33): "Route 15",
    (3, 34): "Route 16",
    (3, 35): "Route 17 (Cycling Road)",
    (3, 36): "Route 18",
    (3, 37): "Route 19",
    (3, 38): "Route 20",
    (3, 39): "Route 21",
    # NB: FRLG splits Route 21 into North (3,39) / South (3,40), so every id after it is one higher than
    # the Kanto route number (audited against the decomp's map_groups.json).
    (3, 40): "Route 21 South",
    (3, 41): "Route 22",
    (3, 42): "Route 23",
    (3, 43): "Route 24",
    (3, 44): "Route 25",
    (1, 5): "S.S. Anne 1F", (1, 6): "S.S. Anne 2F",
    (1, 7): "S.S. Anne 3F", (1, 8): "S.S. Anne B1F", (1, 9): "S.S. Anne Deck",
    (1, 11): "S.S. Anne Captain's Office",
    (30, 0): "Bill's Sea Cottage",   # Route 25 — the SS Anne ticket quest
    # Group 1 — Dungeons
    (1, 0):  "Viridian Forest",
    (1, 1):  "Mt. Moon 1F",
    (1, 2):  "Mt. Moon B1F",
    (1, 3):  "Mt. Moon B2F",
    (1, 4):  "S.S. Anne (exterior)",
    (1, 39): "Victory Road 1F",
    (1, 40): "Victory Road 2F",
    (1, 41): "Victory Road 3F",
    (1, 42): "Rocket Hideout B1F",
    (1, 43): "Rocket Hideout B2F",
    (1, 44): "Rocket Hideout B3F",
    (1, 45): "Rocket Hideout B4F",
    (1, 47): "Silph Co. 1F",
    (1, 48): "Silph Co. 2F",
    (1, 63): "Safari Zone (Center)",
    (1, 71): "Safari Zone Secret House",
    (11, 0): "Safari Zone Entrance",
    (1, 59): "Pokemon Mansion 1F",
    (1, 60): "Pokemon Mansion 2F",
    (1, 61): "Pokemon Mansion 3F",
    (1, 62): "Pokemon Mansion B1F",
    (8, 2):  "Lavender Volunteer House",
    (10, 7): "Celadon Mansion 1F",
    (10, 14): "Celadon Game Corner",
    (10, 15): "Celadon Prize Corner",
    (10, 17): "Celadon Restaurant",
    (11, 7): "Warden's House",
    (11, 9): "Move Deleter's House",
    (4, 3): "Oak's Lab",
    (5, 3): "Viridian Mart",
    (8, 4): "Name Rater's House",
    (17, 0): "Pokemon Day Care",
    (15, 2): "Route 2 East Building",
    (14, 2): "Saffron Dojo",
    (14, 8): "Mr. Psychic's House",
    (1, 95): "Power Plant",
    (22, 1): "Route 11 East Gate 2F",
    (10, 2): "Celadon Dept. Store 3F",
    (12, 3): "Cinnabar Lab Research Room",
    (6, 0): "Pewter Museum 1F",
    (14, 1): "Saffron Copycat's House 2F",
    (9, 0): "Old Rod House",
    (11, 8): "Good Rod House",
    (23, 2): "Super Rod House",
    (9, 3): "Pokemon Fan Club",
    (7, 6): "Cerulean Bike Shop",
    (24, 1): "Route 15 West Gate 2F",
    (1, 36): "Diglett's Cave (North Entrance)",   # Route 2 side
    (1, 37): "Diglett's Cave",
    (1, 38): "Diglett's Cave (South Entrance)",   # Route 11 side
    (16, 0): "Route 4 Magikarp House",
    (25, 0): "Route 16 House",
    (1, 64): "Safari Zone (East)",
    (1, 65): "Safari Zone (North)",
    (1, 66): "Safari Zone (West)",
    (1, 72): "Cerulean Cave 1F",
    (1, 81): "Rock Tunnel 1F",
    (1, 82): "Rock Tunnel B1F",
    (1, 83): "Seafoam Islands 1F",
    (1, 84): "Seafoam Islands B1F",
    (1, 85): "Seafoam Islands B2F",
    (1, 86): "Seafoam Islands B3F",
    (1, 87): "Seafoam Islands B4F",
    (1, 88): "Pokemon Tower 1F",
    (1, 89): "Pokemon Tower 2F",
    (1, 90): "Pokemon Tower 3F",
    (1, 91): "Pokemon Tower 4F",
    (1, 92): "Pokemon Tower 5F",
    (1, 93): "Pokemon Tower 6F",
    (1, 94): "Pokemon Tower 7F",
    (1, 73): "Cerulean Cave 2F", (1, 74): "Cerulean Cave B1F",
    # The Sevii Islands' routes (group 3), from the decomp's map_groups.json. APPENDED on purpose: go_to takes the first partial match, so no Kanto name changes meaning.
    (3, 45): "Kindle Road", (3, 46): "Treasure Beach",                                  # One Island
    (3, 47): "Cape Brink",                                                              # Two Island
    (3, 48): "Bond Bridge", (3, 49): "Three Isle Port",                                 # Three Island
    (3, 54): "Resort Gorgeous", (3, 55): "Water Labyrinth", (3, 56): "Five Isle Meadow", (3, 57): "Memorial Pillar",
    (3, 58): "Outcast Island", (3, 59): "Green Path", (3, 60): "Water Path", (3, 61): "Ruin Valley",
    (3, 62): "Trainer Tower", (3, 63): "Sevault Canyon Entrance", (3, 64): "Sevault Canyon", (3, 65): "Tanoby Ruins",
    # Sevii caves and dungeons (a place's way in comes first, so its bare name finds it)
    (1, 97): "Mt. Ember", (1, 101): "Mt. Ember Summit",
    (1, 98): "Mt. Ember Summit Path 1F", (1, 99): "Mt. Ember Summit Path 2F", (1, 100): "Mt. Ember Summit Path 3F",
    (1, 103): "Mt. Ember Ruby Path 1F", (1, 104): "Mt. Ember Ruby Path B1F", (1, 105): "Mt. Ember Ruby Path B2F", (1, 106): "Mt. Ember Ruby Path B3F",
    (1, 96): "Mt. Ember Ruby Path B4F", (1, 102): "Mt. Ember Ruby Path B5F",
    (1, 107): "Mt. Ember Ruby Path B1F Stairs", (1, 108): "Mt. Ember Ruby Path B2F Stairs",
    (1, 109): "Berry Forest",
    (1, 110): "Icefall Cave", (1, 111): "Icefall Cave 1F", (1, 112): "Icefall Cave B1F", (1, 113): "Icefall Cave Back",
    (1, 114): "Rocket Warehouse",
    (1, 115): "Dotted Hole", (1, 116): "Dotted Hole B1F", (1, 117): "Dotted Hole B2F", (1, 118): "Dotted Hole B3F", (1, 119): "Dotted Hole B4F", (1, 120): "Sapphire Room",
    (1, 121): "Pattern Bush", (1, 122): "Altering Cave",
    (2, 12): "Lost Cave",
    **{(2, 12 + room): f"Lost Cave Room {room}" for room in range(1, 15)},
    (2, 27): "Monean Chamber", (2, 28): "Liptoo Chamber", (2, 29): "Weepth Chamber", (2, 30): "Dilford Chamber",
    (2, 31): "Scufib Chamber", (2, 32): "Rixy Chamber", (2, 33): "Viapois Chamber",
    (2, 34): "Dunsparce Tunnel", (2, 35): "Tanoby Key",
    (2, 10): "Trainer Tower Lobby",
    **{(2, floor): f"Trainer Tower {floor}F" for floor in range(1, 9)},
    # Sevii buildings worth a trip
    (2, 57): "Ember Spa", (33, 0): "Two Island Game Corner", (35, 0): "Four Island Day Care", (35, 4): "Lorelei's House",
    (39, 0): "Selphy's House", (40, 0): "Cape Brink House",
}

DIRECTION_BUTTON: dict[str, str] = {
    "N": "Up", "S": "Down", "E": "Right", "W": "Left"
}

# ── Where things are ─────────────────────────────────────────────────────────
# Compass words and door tiles come from the map data, never from memory: the hand-written ones sent runs to the wrong corner of five towns.
_COLS, _ROWS = ("west", "", "east"), ("north", "", "south")


def _quarter(x: int, y: int, w: int, h: int) -> str:
    row, col = _ROWS[min(2, y * 3 // h)], _COLS[min(2, x * 3 // w)]
    return "-".join(p for p in (row, col) if p) or "centre"


def where_is(town: tuple[int, int], building: tuple[int, int]) -> str:
    """'north-east, door at (36,10)': where `building`'s first door stands on `town`'s map."""
    x, y = next((x, y) for x, y, dest in MAP_WARPS[town] if dest == building)
    return f"{_quarter(x, y, *MAP_DIMS[town])}, door at ({x},{y})"


def _door(town: tuple[int, int], kind: str) -> str:
    """where_is for the town's one building of `kind` (gym / pokecenter / mart)."""
    return where_is(town, next(dest for _x, _y, dest in MAP_WARPS[town] if MAP_KIND.get(dest) == kind))


def _warp_text(here: tuple[int, int], dest: tuple[int, int]) -> str:
    """where_is for a doorway that is not a building's front door: a cave mouth, stairs."""
    return where_is(here, dest).replace("door at", "at")


PALLET, VIRIDIAN, PEWTER, CERULEAN, LAVENDER = (3, 0), (3, 1), (3, 2), (3, 3), (3, 4)
VERMILION, CELADON, FUCHSIA, CINNABAR, SAFFRON = (3, 5), (3, 6), (3, 7), (3, 8), (3, 10)

POST_GAME_PHASE = "post_game"
POST_GAME_OBJECTIVE = ("Objective: the story is finished — the Elite Four and the Champion are beaten. There is no next gym and no set direction: pick from the observation's POST-GAME line "
                       "(quest('todo') lists everything still open) and go_to('<place>') there.")

# phase -> (objective, how to get there, primary compass bearing N/S/E/W, or None when the step is local or has no single bearing). In story order. One entry per phase, so the
# guide can never name a step the phase has passed (it used to take the last entry for the badge count: "clear Silph Co." to a run that still needed the Silph Scope).
STORY_PATH: dict[str, tuple[str, str, str | None]] = {
    "start_choose_starter": (
        "Choose your starter from Prof. Oak's lab in Pallet Town",
        "Walk north out of Pallet Town: Oak stops you and leads you to his lab. quest('new_game') does it.",
        "N"),
    "deliver_oaks_parcel": (
        "Fetch Oak's Parcel from the Viridian City Mart and bring it to Prof. Oak in Pallet Town",
        "Pallet Town → north on Route 1 → the Viridian Mart's clerk → back south to Oak's Lab. quest('new_game') does it.",
        None),
    "pre_brock": (
        "Defeat Brock (Rock type) at Pewter City Gym — use Grass or Water moves",
        f"Viridian City → north on Route 2 → Viridian Forest → Pewter City. The Gym is in the {_door(PEWTER, 'gym')}. Grass, Water and Fighting moves hit Rock and Ground for double.",
        "N"),
    "post_brock_heading_east": (
        "Head to Cerulean City and defeat Misty (Water type) — use Grass or Electric moves",
        f"From Pewter, go east on Route 3, through Mt. Moon, then east on Route 4 to Cerulean City. The Gym is in the {_door(CERULEAN, 'gym')}.",
        "E"),
    "post_misty_heading_south": (
        "Get HM01 Cut from the S.S. Anne in Vermilion City, then defeat Lt. Surge (Electric)",
        "The S.S. Ticket comes from Bill first (Route 24 and 25, north-east of Cerulean: quest('ss_ticket')). Then south on Route 5, the Underground Path and Route 6 to Vermilion City; quest('cut') gets "
        "Cut from the Captain.",
        "S"),
    "post_surge_need_cut": (
        "Get HM01 Cut from the S.S. Anne in Vermilion City",
        "quest('cut') does it: the Captain gives it to you on the ship (you need Bill's S.S. Ticket: quest('ss_ticket')). The way east needs Cut.",
        None),
    "post_surge_heading_east": (
        "Reach Lavender Town via Rock Tunnel, then go to Celadon City for Gym 4: Erika (Grass type) — use Fire, Ice, Flying, or Poison",
        "From Cerulean go east on Route 9, south on Route 10 through Rock Tunnel (bring Repels — it is dark without Flash) to Lavender Town, then west on Route 8, the Underground Path and Route 7 to "
        f"Celadon City. The Gym is in the {_door(CELADON, 'gym')}.",
        "E"),
    "post_erika_need_silph_scope": (
        "Clear the Rocket Hideout under the Game Corner in Celadon to get the Silph Scope",
        "quest('rocket_hideout') does it: Game Corner → beat the Grunt, press the poster switch → down the Hideout (spinner mazes, Lift Key, elevator) → Giovanni on B4F gives the Silph Scope.",
        None),
    "post_silph_scope_clear_tower": (
        "Go to Lavender Town, clear Pokemon Tower to rescue Mr. Fuji and get the Poke Flute from him",
        "quest('pokemon_tower'): the Silph Scope reveals the ghosts, and the Rocket Grunts hold Mr. Fuji on 7F. Then quest('poke_flute'): he gives it to you at his house in Lavender Town.",
        "E"),
    "post_flute_heading_south": (
        "Defeat Koga (Poison type) at Fuchsia City Gym",
        "The Poke Flute wakes the Snorlax on Route 12 (south of Lavender: quest('snorlax')); then Routes 12-15 to Fuchsia City. (The other one, on Route 16 west of Celadon, opens Cycling Road.) "
        f"The Gym is in the {_door(FUCHSIA, 'gym')}. Bring Antidotes and Full Heals — Koga uses Toxic and Smokescreen. Ground/Psychic moves are effective.",
        "S"),
    "post_koga_need_surf": (
        "Get HM03 Surf (Safari Zone Secret House) and HM04 Strength (Warden, Fuchsia)",
        "Call quest('surf') and quest('strength'): they pay the ¥500 entry, walk Safari Zone Center → East → North → West (the areas only connect that way), take the Gold Teeth and HM03 from the Secret "
        "House, and return the teeth to the Warden in Fuchsia for HM04. Wild Pokémon inside are fought with safari('ball'|'bait'|'rock'|'run').",
        None),
    "post_surf_to_saffron_or_cinnabar": (
        "Go to Saffron City — clear Silph Co. and defeat Sabrina (Psychic type)",
        "The gate guards want the Tea (quest('tea')). quest('silph_co') clears Silph Co. (11 floors, Giovanni on 11F); that unblocks Sabrina's Gym, in the "
        f"{_door(SAFFRON, 'gym')}. Use Bug moves (2×) or Dark-type attackers with high SpAtk.",
        None),
    "post_sabrina_to_cinnabar": (
        "Surf to Cinnabar Island and defeat Blaine (Fire type)",
        "Surf south from Fuchsia (Route 19/20) or from Pallet Town (Route 21). The Gym is locked until you have the Secret Key: quest('pokemon_mansion'). It is in the "
        f"{_door(CINNABAR, 'gym')}. Use Water moves — any Surf user works fine. After the badge Bill may ask 'Come with me to One Island?' — answer NO (answer_prompt('no')): the Sevii Islands trip is "
        "not needed for the Elite Four.",
        "S"),
    "post_blaine_to_viridian": (
        "Return to Viridian City and defeat Giovanni (Ground type) at Gym 8",
        f"Fly, or surf north to Pallet Town and walk on to Viridian City. Giovanni's Gym is in the {_door(VIRIDIAN, 'gym')}; team_report shows his party and the types to hit it with.",
        "N"),
    "post_giovanni_to_league": (
        "Defeat the Elite Four: Lorelei (Ice), Bruno (Fighting), Agatha (Ghost), Lance (Dragon), then Champion Gary",
        "From Viridian City go west on Route 22, then north on Route 23 (all 8 badges) and through Victory Road (3 floors, needs Strength) to the Indigo Plateau: quest('victory_road'). Train to level "
        "50–55 first and save before each trainer. team_report shows every opponent's real party, what their attacks are and what to hit them with.",
        "N"),
}

# Where a phase's general bearing is wrong: {phase: {outdoor map: bearing}}.
_WEST_OF_TUNNEL = {LAVENDER: "W", (3, 26): "W", (3, 25): "W", SAFFRON: "W", CELADON: None}
_LOCAL_BEARING: dict[str, dict[tuple[int, int], str | None]] = {
    "pre_brock": {PEWTER: None},
    "post_brock_heading_east": {CERULEAN: None},
    "post_misty_heading_south": {VERMILION: None},
    "post_surge_heading_east": {VERMILION: "N", (3, 24): "N", (3, 23): "N", (3, 28): "S", **_WEST_OF_TUNNEL},
    "post_silph_scope_clear_tower": {LAVENDER: None},
    "post_flute_heading_south": {FUCHSIA: None, CELADON: None},
    "post_sabrina_to_cinnabar": {CINNABAR: None},
    "post_blaine_to_viridian": {VIRIDIAN: None},
    "post_giovanni_to_league": {VIRIDIAN: "W"},
}


def get_travel_direction(state: GameState, milestones=()) -> str | None:
    """Return the current compass bearing (N/S/E/W) or None if no clear direction (none indoors, and none once the game is cleared)."""
    phase = derive_phase(state, milestones)
    if phase not in STORY_PATH or infer_building_type(state.map_bank, state.map_id) == "interior":
        return None
    return _LOCAL_BEARING.get(phase, {}).get((state.map_bank, state.map_id), STORY_PATH[phase][2])


# ── Phase derivation ─────────────────────────────────────────────────────────
# A phase is a short string capturing the current story context.
# Derived from (badges, milestones) each tick — never persisted. The milestones the cartridge can prove are recorded for the run (LongTermMemory.adopt_proven_milestones),
# so a phase does not wait for the model to call record_milestone.

def derive_phase(state: GameState, milestones) -> str:
    b = state.badges
    m = set(milestones)
    if "hall_of_fame" in m:
        return POST_GAME_PHASE
    if b == 0:
        if "starter_chosen" not in m:
            return "start_choose_starter"
        if "delivered_oaks_parcel" not in m:
            return "deliver_oaks_parcel"
        return "pre_brock"
    if b == 1:
        return "post_brock_heading_east"
    if b == 2:
        return "post_misty_heading_south"
    if b == 3:
        if "got_cut" not in m:
            return "post_surge_need_cut"
        return "post_surge_heading_east"
    koga_left = b == 4 or (b in (5, 6) and "beat_koga" not in m and m & {"beat_sabrina", "beat_blaine"})       # the fifth badge need not be Koga's
    if koga_left:
        if "got_silph_scope" not in m and "got_poke_flute" not in m:
            return "post_erika_need_silph_scope"
        if "got_poke_flute" not in m:
            return "post_silph_scope_clear_tower"
        return "post_flute_heading_south"
    if b == 5:
        if "got_surf" not in m:
            return "post_koga_need_surf"
        return "post_surf_to_saffron_or_cinnabar"
    if b == 6:
        if "beat_blaine" in m and "beat_sabrina" not in m:
            return "post_surf_to_saffron_or_cinnabar"
        return "post_sabrina_to_cinnabar"
    if b == 7:
        return "post_blaine_to_viridian"
    return "post_giovanni_to_league"


# ── Route guide ──────────────────────────────────────────────────────────────
# Per-map, per-phase step-by-step guidance. Falls back to the phase's STORY_PATH entry
# when no entry exists. Phase-keyed so Pewter says different things before
# vs. after Brock.

ROUTE_GUIDE: dict[tuple[int, int], dict[str, str]] = {
    PALLET: {
        "start_choose_starter": "You're home in Pallet. Walk NORTH into the tall grass — Prof. Oak stops you and leads you to his lab. Choose your starter from the three balls on the table (quest('new_game') does it). Your rival will battle you right after.",
        "deliver_oaks_parcel":  "Head NORTH to Route 1, through Viridian City Pokemart. Talk to the clerk to receive Oak's Parcel, then return SOUTH to Pallet and give it to Oak.",
    },
    (3, 19): {  # Route 1
        "start_choose_starter":  "Go SOUTH to Pallet Town: Prof. Oak has your starter.",
        "deliver_oaks_parcel":   "Continue NORTH to Viridian Pokemart, or SOUTH back to Pallet once you have the Parcel.",
        "pre_brock":             "Continue NORTH to Viridian, then Route 2.",
    },
    VIRIDIAN: {
        "deliver_oaks_parcel":  f"Enter the Pokemart (blue roof), in the {_door(VIRIDIAN, 'mart')}. Talk to the clerk for Oak's Parcel, then head SOUTH to Pallet.",
        "pre_brock":            "Heal at the Pokemon Center (red roof). Head NORTH onto Route 2 → Viridian Forest → Pewter City. The Gym here is LOCKED until you have 7 badges.",
        "post_blaine_to_viridian": f"The Gym here is NOW open. It's in the {_door(VIRIDIAN, 'gym')} — Giovanni uses Ground types, bring Water/Grass/Ice.",
        "post_giovanni_to_league": "Head WEST onto Route 22 → NORTH on Route 23 → Victory Road → Indigo Plateau. quest('victory_road') does it.",
    },
    (3, 20): {  # Route 2
        "pre_brock": "Go NORTH. The Viridian Forest entrance is on the west side — enter and navigate north through the maze to reach Pewter City.",
    },
    (1, 0): {  # Viridian Forest
        "pre_brock": "Navigate NORTH through the maze. Fight bug trainers for easy XP. Exit at the north gate onto Route 2 north → Pewter.",
    },
    PEWTER: {
        "pre_brock":             f"The Gym (gray building with spikes) is in the {_door(PEWTER, 'gym')}. Brock uses Geodude L12 and Onix L14 — Grass, Water and Fighting moves hit both for double. Heal at the Pokemon Center in the {_door(PEWTER, 'pokecenter')} and stock Potions at the Mart before entering. NOTE: the EAST exit to Route 3 is BLOCKED by a guard until you beat Brock — don't try to leave east yet; beat Brock first.",
        "post_brock_heading_east": "Exit Pewter EAST onto Route 3. Mt. Moon is past its east end, on Route 4.",
    },
    (3, 21): {  # Route 3
        "post_brock_heading_east": "Travel EAST (lots of easy XP from the trainers here); the road turns NORTH onto Route 4 at the end, where a Pokemon Center stands beside Mt. Moon.",
    },
    (1, 1): {  # Mt. Moon 1F
        "post_brock_heading_east": "go_to('Cerulean City') walks the cave: ladders down to B1F and B2F, past the Rocket grunts, and out onto Route 4's east side. Grab Moon Stones if you see them.",
    },
    (3, 22): {  # Route 4
        "post_brock_heading_east": f"West side: heal at the Pokemon Center in the {where_is((3, 22), (16, 0))} (a salesman inside sells a Magikarp, optional: quest('magikarp')), then enter Mt. Moon in the {_warp_text((3, 22), (1, 1))}. Out of the cave on the east side: go EAST into Cerulean City.",
    },
    CERULEAN: {
        "post_brock_heading_east": f"The Gym is in the {_door(CERULEAN, 'gym')}. Misty's Starmie L21 is dangerous — Grass and Electric moves hit it for double. Heal and stock Super Potions first. The Pokemon Center is in the {_door(CERULEAN, 'pokecenter')}.",
        "post_misty_heading_south": "First the S.S. Ticket from Bill, NORTH over Nugget Bridge (quest('ss_ticket')), if you don't have it. Then SOUTH onto Route 5 toward Vermilion City (go_to finds the way through the robbed house; the Rocket behind it has TM28 Dig: quest('dig')).",
    },
    (3, 23): {  # Route 5
        "post_misty_heading_south": f"Saffron's gate is shut for now: take the Underground Path, in the {_warp_text((3, 23), (1, 30))}, to Route 6. A Day Care is here (optional).",
    },
    (3, 24): {  # Route 6
        "post_misty_heading_south": "Continue SOUTH into Vermilion City.",
    },
    VERMILION: {
        "post_misty_heading_south": f"Board the S.S. Anne at the dock in the {_warp_text(VERMILION, (1, 4))} with Bill's S.S. Ticket — fight through trainers to the Captain's cabin, he gives you HM01 Cut (quest('cut') does it). Then Lt. Surge's Gym in the {_door(VERMILION, 'gym')}, behind a tree you Cut. Surge uses Electric (Ground-type Pokémon are immune to it). Solve the trash-can switch puzzle to reach him.",
        "post_surge_need_cut":     f"You still need HM01 Cut: the S.S. Anne waits at the dock in the {_warp_text(VERMILION, (1, 4))} until you have it — quest('cut'). Cut opens Route 9, the way east.",
        "post_surge_heading_east": "Exit NORTH back to Cerulean, then head EAST via Route 9 (a tree blocks the path — use Cut).",
    },
    LAVENDER: {
        "post_surge_heading_east":      "Small town. Pokemon Tower is here but you need the Silph Scope (from Celadon Rocket Hideout) to clear it. Continue WEST on Route 8 → Underground Path → Route 7 → Celadon City for Gym 4.",
        "post_silph_scope_clear_tower": f"Go to the Pokemon Tower, in the {where_is(LAVENDER, (1, 88))}. quest('pokemon_tower') climbs it and rescues Mr. Fuji on 7F; then quest('poke_flute') at his house in the {where_is(LAVENDER, (8, 2))}.",
        "post_flute_heading_south":     "Exit SOUTH onto Route 12. A Snorlax blocks the path — use the Poke Flute. Continue SOUTH to Fuchsia via Routes 12-15.",
    },
    CELADON: {
        "post_surge_heading_east":      f"The Gym is in the {_door(CELADON, 'gym')}, behind a tree you Cut. Erika uses Grass — Flying/Fire/Ice moves win. The Game Corner is in the {where_is(CELADON, (10, 14))}: the Rocket Hideout under it is the next step after the badge.",
        "post_erika_need_silph_scope":  "quest('rocket_hideout') does it: the Game Corner Grunt + poster switch, the hideout's four floors (spinner mazes, Lift Key, elevator) and Giovanni on B4F, who drops the Silph Scope.",
        "post_silph_scope_clear_tower": "Head EAST via Route 7 → Underground Path → Route 8 → Lavender Town. Use the Silph Scope in Pokemon Tower.",
    },
    SAFFRON: {
        "post_flute_heading_south":        "The city is occupied by Rockets — most buildings are blocked. You need to clear Silph Co. to unlock Sabrina's Gym. But first head to Fuchsia for Koga and Surf.",
        "post_surf_to_saffron_or_cinnabar": f"Enter Silph Co., in the {where_is(SAFFRON, (1, 47))}: quest('silph_co') clears it (11 floors of teleporters, your rival on 7F, then a free Lapras, and Giovanni on 11F). Then challenge Sabrina's Gym in the {_door(SAFFRON, 'gym')}.",
    },
    FUCHSIA: {
        "post_flute_heading_south":        f"The Gym is in the {_door(FUCHSIA, 'gym')} (Koga — Poison). The Safari Zone is in the {where_is(FUCHSIA, (11, 0))}: HM03 Surf is in the Secret House at its far end, and its Gold Teeth get you HM04 Strength from the Warden.",
        "post_koga_need_surf":             "quest('surf') (Safari Zone Secret House) and quest('strength') (Gold Teeth → the Warden in Fuchsia).",
        "post_surf_to_saffron_or_cinnabar": "Next is Saffron City: fly or walk there and clear Silph Co. (quest('silph_co')). Cinnabar Island (exit SOUTH and SURF down Route 19-20) can also come first.",
    },
    CINNABAR: {
        "post_surf_to_saffron_or_cinnabar": f"The Gym is in the {_door(CINNABAR, 'gym')}. Blaine uses Fire — bring any Water user (your Surf Pokemon works). It is locked: the Secret Key is in the Pokemon Mansion, in the {where_is(CINNABAR, (1, 59))} — quest('pokemon_mansion').",
        "post_sabrina_to_cinnabar":         f"The Secret Key from the Pokemon Mansion, in the {where_is(CINNABAR, (1, 59))}, opens the Gym in the {_door(CINNABAR, 'gym')}. quest('pokemon_mansion') gets the Key. Surf users destroy Blaine.",
    },
}


def get_route_guidance(state: GameState, milestones: list[str]) -> str:
    """Return 2-5 line guidance for the current (map, phase). Falls back to
    the phase's STORY_PATH entry when no specific entry exists."""
    map_key = (state.map_bank, state.map_id)
    phase    = derive_phase(state, milestones)

    # Indoors, the outdoor route ("go north to Route 1") is unreachable until you
    # leave the building — lead with the exit, but also state the objective to
    # pursue once outside so the agent has a destination the moment it leaves
    # (otherwise it lingers/loops indoors, e.g. re-challenging a beaten gym).
    if infer_building_type(state.map_bank, state.map_id) == "interior":
        lines = [
            f"Current location: indoors (map {state.map_bank}/{state.map_id})",
            f"Phase: {phase}",
            "You are INSIDE a building. Leave it first: walk onto a door/exit tile "
            "(the EXITS line in the observation names the one to take), then resume the route outside.",
        ]
        if phase == POST_GAME_PHASE:
            lines.append(f"Once outside: {POST_GAME_OBJECTIVE}")
            return "\n".join(lines)
        obj, hint, _d = STORY_PATH[phase]
        lines.append(f"Once outside, your objective: {obj}")
        lines.append(f"Route: {hint}")
        return "\n".join(lines)

    location = MAP_NAMES.get(map_key, f"unknown area (bank={state.map_bank}, id={state.map_id})")
    lines = [f"Current location: {location}", f"Phase: {phase}"]
    if phase == POST_GAME_PHASE:
        return "\n".join([*lines, POST_GAME_OBJECTIVE])

    specific = ROUTE_GUIDE.get(map_key, {}).get(phase)
    if specific:
        lines.append(specific)
    else:
        obj, hint, _d = STORY_PATH[phase]
        lines.append(f"Objective: {obj}")
        lines.append(f"Route: {hint}")
        direction = get_travel_direction(state, milestones)
        if direction:
            lines.append(f"Travel direction: {direction} — generally press {DIRECTION_BUTTON[direction]}")
        phases = list(STORY_PATH)
        ahead = phases[phases.index(phase) + 1:]
        if ahead:
            lines.append(f"After that: {STORY_PATH[ahead[0]][0]}")

    return "\n".join(lines)


# ── Building-interior knowledge ──────────────────────────────────────────────
# Generic per-building-type advice for when the agent is indoors.

# Only "interior" is reachable: infer_building_type() cannot distinguish
# Center/Mart/Gym from the (bank, id) alone, and building interiors aren't in
# MAP_NAMES. Center/Mart/Gym visual identification is covered by the system
# prompt's screenshot guidance instead. (Per-map overrides live in BUILDING_DETAIL.)
BUILDING_TYPE_GUIDE: dict[str, str] = {
    "interior": "You're INDOORS. To leave, call walk_to on the tile the EXITS line recommends: it paths there and steps through.",
}

# Story-critical interior overrides. Keyed on (map_bank, map_id).
BUILDING_DETAIL: dict[tuple[int, int], str] = {
    (1, 47): f"Silph Co. 1F: the stairs up are in the {_warp_text((1, 47), (1, 48))}, the elevator in the {_warp_text((1, 47), (1, 58))}. quest('silph_co') does the building: the Card Key, your rival on 7F, Giovanni on 11F. Exit is SOUTH.",
    (1, 42): "Rocket Hideout B1F: quest('rocket_hideout') goes through the spinner floors to the Lift Key, then the elevator to Giovanni on B4F, who drops the Silph Scope.",
    (1, 45): "Rocket Hideout B4F: Giovanni is here. Defeat him for the Silph Scope. His side is only reached by the elevator, which needs the Lift Key from the Grunt on this floor's west side.",
    (1, 88): f"Pokemon Tower 1F: the stairs up are in the {_warp_text((1, 88), (1, 89))}. You need the Silph Scope to see the ghosts. Climb to 7F for Mr. Fuji.",
    (1, 94): "Pokemon Tower 7F: Defeat the Rocket grunts holding Mr. Fuji. He gives you the Poke Flute at his house after the rescue.",
}


def place_name(mp: tuple[int, int]) -> str:
    """What to call a map that MAP_NAMES leaves out (most interiors): 'the Pokémon Center (14, 6)', else the game's own map name in words
    ('Saffron City Gym'). Never a guess: a map nobody named is 'map 14,3'."""
    import re
    from knowledge.area_facts import MAP_IDS
    from knowledge.map_graph import MAP_KIND
    if MAP_KIND.get(mp) == "pokecenter":
        return f"the Pokémon Center ({mp[0]}, {mp[1]})"
    name = next((n for n, ids in MAP_IDS.items() if ids == mp), "")
    words = re.sub(r"(?<=[a-z])(?=[A-Z0-9])|(?<=[A-Z])(?=[A-Z][a-z])", " ", name.replace("_", " "))
    return words or f"map {mp[0]},{mp[1]}"


def infer_building_type(bank: int, id: int) -> str | None:
    """Return a building-type key for BUILDING_TYPE_GUIDE, or None if outdoor/dungeon."""
    if bank == 3:           # Outdoor towns and routes
        return None
    if bank == 1:           # Dungeons — handled by STORY_PATH direction hints
        return None
    return "interior"       # Anything else: give a generic indoor hint


def get_building_guidance(bank: int, id: int) -> str | None:
    """Specific override if present, else generic type guide, else None."""
    if (bank, id) in BUILDING_DETAIL:
        return BUILDING_DETAIL[(bank, id)]
    t = infer_building_type(bank, id)
    return BUILDING_TYPE_GUIDE.get(t) if t else None


def nearest_mart(cur, exclude=()):
    """The nearest place to SHOP: a Mart, or a Pokémon Center with a clerk of its own (the Indigo Plateau's) — whichever the route reaches first. The map graph has one kind per
    map, so the Plateau's Center was only ever a Center and a shop() from the League walked back through Victory Road to Viridian's Mart."""
    from knowledge.map_graph import nearest_of_kind
    from knowledge.shop_stock import SHOPS
    mart, center = nearest_of_kind(cur, "mart", exclude=exclude), nearest_of_kind(cur, "pokecenter", exclude=exclude)
    if center and (center[0] in {(b, m) for b, m, *_ in SHOPS}) and (mart is None or len(center[1]) < len(mart[1])):
        return center
    return mart
