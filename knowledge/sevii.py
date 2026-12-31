"""The Sevii story chain's flags, vars, maps and tiles (pure; read from the pokefirered decomp — data/maps/*, include/constants/flags.h, vars.h) — the data behind agent/skills/sevii.py (#360)."""

# ── progress ─────────────────────────────────────────────────────────────────────────────────────────────
VAR_ONE_ISLAND = 0x4076            # VAR_MAP_SCENE_ONE_ISLAND_POKEMON_CENTER_1F: 1 Tri-Pass, 2 meteorite delivered, 3 sailed home, 4 Ruby asked, 5 Rainbow Pass, 6-7 Sapphire delivered
VAR_CINNABAR = 0x4071              # 1 Bill waits outside the Gym, 2 in the Pokémon Center, 3 back from Sevii, 4 done
VAR_CINNABAR_CENTER = 0x408A       # 1: Bill and you are walking out of the Center to sail
VAR_GAME_CORNER = 0x4079           # Two Island's Game Corner: 0 not visited, 1 asked, 2 Lostelle rescued, 3 reunited, 4 running
VAR_THREE_ISLAND = 0x407B          # 2 the bikers are there, 3 they challenged you, 4 beaten
VAR_MT_EMBER = 0x407F              # 1: the grunts' password scene is waiting

FLAG_DETOUR_FINISHED = 0x2A1       # set entering Three Island's port (where the ferry lands, BEFORE the bikers); the PC storage works again
FLAG_RESCUED_LOSTELLE = 0x2A3
FLAG_GAME_CLEAR = 0x82C
FLAG_NATIONAL_DEX = 0x840
FLAG_CAN_LINK_WITH_RS = 0x844      # the Network Machine is linked
FLAG_TANOBY_UNLOCKED = 0x849
FLAG_VISITED_ONE_ISLAND = 0x89B
FLAG_GOT_RUBY = 0x2DD
FLAG_RECOVERED_SAPPHIRE = 0x2DC
FLAG_SAPPHIRE_TAKEN = 0x2D8        # FLAG_LEARNED_YES_NAH_CHANSEY: the thief ran off with it and gave the warehouse password
FLAG_WAREHOUSE_OPEN = 0x2D6
FLAG_CUT_DOTTED_HOLE = 0x2E3
FLAG_LORELEI_RESCUED = 0x08E       # FLAG_HIDE_RUIN_VALLEY_SCIENTIST: set by the Icefall Cave scene; the scientist leaves the Dotted Hole's door
FLAG_MT_EMBER_ROCKETS_GONE = 0x089
FLAG_PICKED_HM07 = 0x1F1
NEED_KANTO_CAUGHT = 60             # Prof. Oak's bar for the National Pokédex

MOVE_CUT, MOVE_STRENGTH, MOVE_WATERFALL = 15, 70, 127



def detour_done(flag, var) -> bool:
    """The first Sevii trip is over: Three Island's bikers are beaten AND the port has been entered. The port's flag alone does not say so — the Seagallop lands there, before the
    bikers (a watched run's quest reported the trip finished with their challenge still waiting). A delivered Meteorite or a rescued Lostelle come after both."""
    if var(VAR_ONE_ISLAND) >= 2 or flag(FLAG_RESCUED_LOSTELLE):
        return True
    return bool(flag(FLAG_DETOUR_FINISHED)) and var(VAR_THREE_ISLAND) >= 4


def home_hint(flag) -> str:
    """How to get back to Kanto after the first trip: nothing to add once Lostelle is rescued (Bill has sailed the party home)."""
    return "" if flag(FLAG_RESCUED_LOSTELLE) else " The way home is Lostelle's rescue: quest('berry_forest') (Bill sails you back once it is done)."


# ── maps (bank, id) ──────────────────────────────────────────────────────────────────────────────────────
PALLET_TOWN, OAKS_LAB = (3, 0), (4, 3)
CINNABAR, CINNABAR_CENTER = (3, 8), (12, 5)
ONE_CENTER = (32, 0)
TWO_GAME_CORNER = (33, 0)
THREE_ISLAND, THREE_PORT = (3, 14), (3, 49)
BERRY_FOREST = (1, 109)
MT_EMBER = (1, 97)
RUBY_PATH_B5F = (1, 102)
RUIN_VALLEY = (3, 61)
SAPPHIRE_ROOM = (1, 120)
FIVE_MEADOW, WAREHOUSE = (3, 56), (1, 114)
ICEFALL_ENTRANCE, ICEFALL_1F, ICEFALL_B1F, ICEFALL_BACK = (1, 110), (1, 111), (1, 112), (1, 113)
SEVAULT_CANYON, TANOBY_KEY = (3, 64), (2, 35)

# ── tiles ────────────────────────────────────────────────────────────────────────────────────────────────
BILL_IN_CENTER = (11, 5)
CELIO = (15, 6)
ONE_CENTER_FAREWELL = (13, 7)      # crossing x=12 with the meteorite delivered starts the goodbye scene and the sail home
LOSTELLES_DAD = (5, 5)
BIKER_INTRO, BIKER_FIGHT = (9, 27), (9, 26)
LOSTELLE = (4, 8)
PROF_OAK = (6, 3)
MT_EMBER_PASSWORD_SPOT = (38, 43)
MT_EMBER_GRUNTS = ((41, 40), (42, 40))
RUBY_PATH_DOOR = (42, 39)
RUBY = (7, 7)
# The warp to take on each floor of the Ruby Path, down to the Ruby and back out (the stair maps are the shortcut's).
RUBY_PATH_DOWN = {(1, 103): (1, 1), (1, 104): (6, 1), (1, 105): (13, 9), (1, 106): (5, 19), (1, 96): (14, 14)}
RUBY_PATH_UP = {(1, 102): (11, 7), (1, 96): (4, 2), (1, 106): (1, 4), (1, 105): (1, 7), (1, 104): (9, 21), (1, 103): (22, 17), (1, 107): (1, 5), (1, 108): (1, 4)}
DOTTED_HOLE_SPOT = (24, 25)        # CutMoveRuinValleyCheck: stand here facing north and use Cut from the party menu
DOTTED_HOLE_DOOR = (24, 24)
# The braille says which way on each floor (up, left, right, down): only that warp goes deeper, the others drop you back to 1F.
DOTTED_HOLE_DOWN = {(1, 115): (6, 5), (1, 116): (6, 1), (1, 117): (1, 5), (1, 118): (11, 5), (1, 119): (6, 9)}
DOTTED_HOLE_OUT = {(1, 120): (11, 7), (1, 115): (6, 9)}
SAPPHIRE = (7, 7)
WAREHOUSE_DOOR = (12, 21)
WAREHOUSE_EXIT = (24, 25)
GIDEON = (27, 4)
# Icefall Cave. 1F falls into three parts: the west (both doors to the Entrance), the north-east, and the HM07 room in the south-east, which only ledges lead out of (westwards). HM07 is reached by
# dropping through the north thin ice, crossing B1F to the ladder up into the north-east, dropping again there and sliding across B1F's ice to the ladder into the HM07 room. Stepping onto thin ice
# cracks it, stepping onto cracked ice falls: (tile to stand on, direction of the ice).
HM07_BALL = (12, 16)
ICE_DROP_WEST = ((7, 3), "Right")
ICE_DROP_NORTH_EAST = ((15, 9), "Right")
LADDER_B1F_TO_NORTH_EAST, LADDER_B1F_TO_HM07, LADDER_B1F_TO_WEST = (12, 3), (15, 16), (12, 12)
ICEFALL_LOWER_DOOR = (10, 21)      # Entrance -> 1F, below the waterfall
ICEFALL_LOWER_EXIT = (3, 17)       # 1F -> back to it
ICEFALL_UPPER_DOOR = (9, 7)        # Entrance -> 1F, above the waterfall
WATERFALL_FOOT = (17, 21)          # surfing here, facing north
ICEFALL_ROOM_DOOR = (3, 6)         # 1F -> the back room
ICEFALL_SCENE = (12, 18)           # walking here in the back room starts Lorelei's scene
TANOBY_KEY_DOOR = (7, 17)

# ── the Tanoby Key room ──────────────────────────────────────────────────────────────────────────────────
# Seven switches, seven boulders: a switch counts once a boulder has been pushed onto it, even if it moves on. The room resets on every entry and has no wild Pokémon, so one fixed solution is enough:
# (tile to stand on, direction to push), from the entrance with the boulders where the map puts them. Solved offline over the map's collision grid; the live test replays it.
TANOBY_PUSHES = (
    ((7, 10), "Left"), ((5, 11), "Up"), ((5, 10), "Up"), ((7, 10), "Right"), ((9, 11), "Up"), ((9, 10), "Up"), ((7, 7), "Up"), ((7, 6), "Up"), ((7, 5), "Up"), ((7, 4), "Up"),
    ((7, 6), "Right"), ((5, 6), "Right"), ((7, 7), "Up"), ((7, 6), "Up"), ((8, 4), "Left"), ((7, 4), "Left"), ((6, 4), "Left"), ((9, 9), "Left"), ((7, 10), "Up"), ((7, 9), "Up"),
    ((7, 8), "Up"), ((7, 7), "Up"), ((7, 6), "Up"), ((6, 4), "Right"), ((7, 4), "Right"), ((8, 4), "Right"), ((6, 10), "Up"), ((6, 9), "Up"), ((6, 8), "Up"), ((7, 6), "Left"),
)
TANOBY_ROOM_EXIT = (7, 13)
