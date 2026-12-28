"""Stage a sweep area for quest('sweep <area>') on the real game, and drive the sweep until the area is done: shared by test_sweep_areas_live.py and
tools/check_area_sweeps.py.

The walking, the routing and the pick-ups are the real thing. Fights are not the subject: the team is L70 with full PP and every foe is set to 1 HP, wild Pokémon
are kept off with Repel, and the story flags that shut a road (Snorlax, the thirsty guards, a sailed S.S. Anne) are set to their open state."""
import json

from game.constants import Addr
from game.state import GameContext
from knowledge import sweeps
from knowledge.area_sweeps import AREAS
from knowledge.fly_spots import FLY_SPOTS

TEAM_MOVES = ((57, 15, 70, 148), (19, 57, 17, 15), (94, 85, 127, 53), (34, 89, 70, 249), (57, 58, 85, 89), (53, 89, 34, 249))     # Surf / Cut / Strength / Flash / Fly … across the party
KEY_ITEMS = (360, 359, 350, 265, 351, 369)

# area -> where the sweep is called from: a map to stand on (its entrance, or bank, id, x, y), or a town to Fly to
STARTS = {
    "Viridian Forest": (1, 0), "Mt. Moon": (1, 1), "Rock Tunnel": (1, 81), "Rocket Hideout": (1, 42), "Pokémon Tower": (1, 90), "Silph Co.": (1, 47),
    "Pokémon Mansion": (1, 59), "Power Plant": (1, 95), "Seafoam Islands": (1, 83), "Victory Road": (1, 39),
    "Pewter Gym": (6, 2), "Cerulean Gym": (7, 5), "Vermilion Gym": (9, 6), "Celadon Gym": (10, 16), "Fuchsia Gym": (11, 3), "Saffron Gym": (14, 3),
    "Cinnabar Gym": (12, 0), "Viridian Gym": (5, 1),
    "S.S. Anne": "Vermilion City", "Safari Zone": "Fuchsia City", "Routes 2-4, Viridian, Pewter, Cerulean": "Pewter City", "Routes 24-25": "Cerulean City",
    "Routes 9-10": "Cerulean City", "Routes 6-8, Saffron, Vermilion": "Saffron City", "Routes 11-15, Fuchsia": "Fuchsia City",
    "Routes 16-18, Celadon (Cycling Road)": "Celadon City", "Routes 19-21": "Fuchsia City",
    "Kindle Road / Mt. Ember": (3, 12, 14, 6), "Two-Three Island (Cape Brink, Bond Bridge, Berry Forest)": (3, 14, 3, 32),
    "Four Island / Icefall Cave": (3, 15, 18, 21), "Five Island region": (3, 16, 18, 7), "Six Island region": (3, 18, 11, 12), "Seven Island region": (3, 17, 12, 4),
    "Cerulean Cave": "Cerulean City",
}
# The islands behind the Rainbow Pass, and the cave the Network Machine opens.
FAR_ISLANDS = ("Four Island / Icefall Cave", "Five Island region", "Six Island region", "Seven Island region")


def post_story_team(live, fixture: str = "league_door") -> None:
    """A post-story team with every HM it needs, every badge, every town to fly to and the key items (wherever `fixture` left the player)."""
    live.load(fixture)
    for i, moves in enumerate(TEAM_MOVES[: len(live.r.read_party())]):
        live.patch_mon(i, moves=list(moves), pps=[30] * 4)
    live.league_ready(70)
    live.set_badges(0xFF)
    for flag in range(0x890, 0x8A0):                                   # every town visited: Fly works
        live.set_flag(flag)
    for item in KEY_ITEMS:
        live.give_key_item(item)
    live.set_money(500000)
    live.set_flag(0x271)                                               # FLAG_GOT_BICYCLE: the Cycling Road's gate guard reads the flag, not the Bag
    live.set_flag(0x237, False)                                        # the S.S. Anne is still in harbour
    live.set_flag(0x87, False)
    live.set_var(0x407E, 0)
    for flag in (0x2A6, 0x253, 0x054, 0x080, 0x246, 0x250, 0x3E):      # the guards had their Tea, both Snorlax are gone, Silph Co. is freed (and its Lapras taken)
        live.set_flag(flag)
    live.set_flag(0x055)                                               # FLAG_HIDE_VIRIDIAN_GIOVANNI: he has left his Gym (the Macho Brace lies where he stood)
    live.set_flag(0x034)                                               # FLAG_HIDE_TOWER_FUJI: Mr. Fuji is rescued and home (the Soothe Bell lies where he stood)
    live.set_var(0x405C, 1)                                            # Silph's scenes are played: the rival on 7F, Giovanni on 11F
    live.set_var(0x4060, 1)


def stage(live, area: str) -> None:
    """post_story_team at `area`'s door with that area's trainers and item balls open again."""
    post_story_team(live)
    live.set_var(0x4076, 4)                                            # the Tri-Pass trip is done: the first three islands are open
    live.set_var(0x4071, 4)
    live.give_key_item(367)
    for flag in (0x079, 0x07E, 0x091):                                 # Three Island's biker gang has left the road
        live.set_flag(flag)
    live.set_var(0x407B, 5)
    if area == "Rocket Hideout":                                       # after the story: the Lift Key is found
        live.set_flag(0x2A5)
        live.give_key_item(356)
    if area in FAR_ISLANDS or area == "Cerulean Cave":                  # the whole Sevii story done: the Rainbow Pass, the Dotted Hole and the warehouse open, the cave's guard gone
        live.set_var(0x4076, 6)
        live.give_key_item(368)
        for flag in (0x2E3, 0x2D6, 0x08E, 0x2DC, 0x844, 0x089, 0x05C):    # 0x05C: the Cerulean Cave guard is gone
            live.set_flag(flag)
        live.set_flag(0x088, False)                                    # the Five Island Rockets are still about: their trainers are part of the count
    for flag in range(2192, 2203):
        live.set_flag(flag)
    for flag in (*AREAS[area]["trainers"], *AREAS[area]["items"]):
        live.set_flag(flag, False)
    start = STARTS[area]
    if isinstance(start, str):
        live.warp_to((3, 0), 6, 8)                                     # outdoors in Pallet, then a real Fly
        live.c._execute("fly_to", json.dumps({"town": start}))
        live.c._advance_to_control(tries=20)
        assert tuple(live.r.read_current_map()) == FLY_SPOTS[start.lower()][0], (start, live.r.read_current_map())
    else:
        live.warp_to(start[:2], *start[2:])                            # (bank, id) and, for an island town, the tile outside a door


def win_battle(live) -> bool:
    """Stage the outcome, not the fight: every foe is set to 1 HP and the lead attacks; a Safari encounter is run from. True once back on the field."""
    if live.c._in_safari_battle():
        live.c._execute("safari", json.dumps({"action": "run"}))
        live.c._advance_to_control(tries=30)
        return live.r.detect_context() != GameContext.IN_BATTLE
    for turn in range(60):
        context = live.r.detect_context()
        if context in (GameContext.TRANSITIONING, GameContext.IN_MENU):    # a battle's own party screen (a press below opened it), or the fade out: back out, look again
            live.m.tap("B")
            live.m.tick(60)
            continue
        if context != GameContext.IN_BATTLE:
            break
        live.heal_hp()
        live.set_foe_hp(1)
        if live.r.is_double_battle():                                  # the right-hand foe too
            live.m.write16(Addr.BATTLE_MON0_SPECIES + 3 * Addr.BATTLE_MON_SIZE + 0x28, 1 if live.r.battler_hp(3) else 0)
        live.m.tick(30)                                                # a fight just started: the battle structs fill a moment after the screen changes
        moves = [m for m in live.r.read_active_battle_moves()[1] if m] or [m for m in live.r.read_party()[0].move_names if m]     # the free switch may have sent in another member
        out = live.c._execute("use_move", json.dumps({"move": moves[turn % len(moves)]}))
        if "switch_pokemon" in out and "faint" in out:                 # the foe knocked the active one out: the game waits for a replacement
            for slot in range(2, len(live.r.read_party()) + 1):
                live.c._execute("switch_pokemon", json.dumps({"target": str(slot)}))
                if live.r.detect_context() == GameContext.IN_BATTLE:
                    break
            continue
        if "used" not in out.lower() and "is chosen" not in out:       # a move-learn or switch prompt is up ("is chosen": the first of two choices in a two-on-two battle)
            for button in ("B", "B", "A"):
                if live.r.detect_context() != GameContext.IN_BATTLE:
                    break
                live.m.tap(button)
                live.m.tick(40)
    live.c._advance_to_control(tries=30)
    return live.r.detect_context() != GameContext.IN_BATTLE


def clear(live, area: str, calls: int = 600, say=None) -> tuple[list, list, str]:
    """Call the sweep until the area is done or stops moving: (trainers left, items left, the last answer), each left one as (map, x, y)."""
    flag = live.r.read_flag
    out, same, last = "", 0, None
    for n in range(calls):
        live.repel()
        live.heal_hp()
        context = live.r.detect_context()
        if context == GameContext.IN_BATTLE:
            if not win_battle(live):
                out = f"stuck in a battle on {live.r.read_current_map()}: {out}"
                break
            continue
        for i in range(len(live.r.read_party())):
            live.patch_mon(i, pps=[30] * 4)
        if context != GameContext.OVERWORLD:
            live.c._advance_to_control(tries=20)
            if live.r.detect_context() not in (GameContext.OVERWORLD, GameContext.IN_BATTLE):
                live.c._execute("close_menus", "{}")
        out = live.c._quest_tool("sweep " + area)
        got = sweeps.progress(area, flag)
        state = (got["trainers"][0], got["items"][0], tuple(live.r.read_current_map()), tuple(live.r.read_player_pos()))
        if say:
            say(f"  [{n}] {state} {out[:220]!r}")
        if got["trainers"][0] == got["trainers"][1] and got["items"][0] == got["items"][1]:
            break
        same = same + 1 if state == last and live.r.detect_context() != GameContext.IN_BATTLE else 0
        last = state
        if same >= 4:
            break
    d = AREAS[area]
    return ([(tuple(m), x, y) for f, m, x, y in d["trainer_pos"] if not flag(f)],
            [(tuple(m), x, y) for f, m, x, y in d["item_pos"] if not flag(f)], out)
