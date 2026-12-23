"""Story / capability gates the router must respect (pure data + logic; no I/O).

A gate says "entering this map needs X". go_to asks `unmet_gates(route, have)` BEFORE walking, so it can
pick another route or tell the model what to get first (instead of marching into a locked road, a
Snorlax, a guard or open water and stalling). Requirements are stable facts of the game; the hint
says where to get the thing."""
from dataclasses import dataclass

# key item ids (pokefirered constants/items.h)
SILPH_SCOPE, POKE_FLUTE, SECRET_KEY, CARD_KEY, TEA, BICYCLE = 359, 350, 351, 355, 369, 360
# HM move id -> (name, badge bit index that lets you use it in the field)
HM_BADGE = {"Cut": (15, 1), "Fly": (19, 2), "Strength": (70, 3), "Surf": (57, 4), "Flash": (148, 0)}


@dataclass(frozen=True)
class Req:
    kind: str            # "key_item" | "hm" | "badges" | "flag" | "flag_clear" (met while the flag is NOT set) | "level"
    value: object        # item id | HM name | badge count | world-map flag | the party's best level
    hint: str
    alt_flag: int | None = None   # satisfied if this system flag is set (e.g. already visited)
    only_exits: tuple = ()        # when set, the gate only matters if the route leaves the map outdoors by a seamless connection in one of these directions


SS_TICKET = 265
_SS_HINT = ("Cerulean's exits stay blocked (a Slowbro + Lass south, a policeman east) until you have the "
            "SS Anne ticket — call quest('ss_ticket') (Bill's Sea Cottage, Route 25).")

_PEWTER_HINT = ("Pewter City's east side is closed until Brock is beaten: the Gym Guide grabs you on the way ('Brock's looking for challengers! "
                "Follow me!') and walks you to the gym door again and again, so heading east just loops. Win the Boulder Badge first: "
                "go_to('gym'), heal(), save_state(), then challenge_leader().")

_RIVAL_HINT = ("Your rival ambushes you at Cerulean's north exit on the way to Route 24 (Pidgeotto L17, Abra L16, Rattata L15 and a starter L18 that "
               "counters yours) and you must WIN — a loss sends you to the Center and he is waiting again. Don't grind on Route 24 or Route 25 and don't "
               "send an autopilot there: raise your best Pokémon to L21 first (grind on Route 4 / Route 3 / Route 2, not north), heal(), save_state(), then "
               "walk north yourself (walk_to / go_to_map('Up') from Cerulean) and fight him by hand with use_move / switch_pokemon (Fire beats a Grass "
               "starter's counter, Flying hits Grass).")

_FLY_HINT = ("Past Victory Road there is no grass to train on and no quick way home: the Plateau's Center is the only one, and the way back south is the cave's boulder puzzle in reverse. "
             "Get Fly first — quest('fly') (HM02, the house at Route 16's west end), teach_move('Fly') to a Pokémon, and train the team up before you go: the Elite Four wants a best Pokémon "
             "of L54 and five at L46+.")

MAP_GATES: dict[tuple[int, int], list[Req]] = {
    (3, 43): [Req("level", 21, _RIVAL_HINT, alt_flag=0x29B)],     # Route 24: Cerulean's rival ambush; FLAG_GOT_FAME_CHECKER is set when that scene ends
    (3, 21): [Req("badges", 1, _PEWTER_HINT)],           # Route 3, Pewter's east exit (checked against the GAME's badge byte, not memory)
    (9, 6): [Req("hm", "Cut", "Vermilion Gym's door is blocked by a Cut tree: get HM01 Cut from the captain "
                 "of the S.S. Anne (board at Vermilion's harbor with the SS Ticket), teach it "
                 "(teach_move) to a Pokémon, then use_hm('Cut') on the tree. quest('cut') does the first two steps.")],
    (3, 23): [Req("key_item", SS_TICKET, _SS_HINT)],     # Route 5 (Cerulean's south exit)
    (3, 27): [Req("key_item", SS_TICKET, _SS_HINT)],     # Route 9 (Cerulean's east exit)
    (1, 94): [Req("key_item", SILPH_SCOPE,
                  "Pokémon Tower 7F is blocked by ghosts until you have the Silph Scope "
                  "(Celadon Rocket Hideout B4F: quest('rocket_hideout') does it).")],
    (3, 10): [Req("key_item", TEA,
                  "Saffron City's gate guards want Tea — the old woman in Celadon Mansion (Condominiums) 1F gives it away: quest('tea'). "
                  "Then walk into any Saffron gate house (Routes 5-8): the guard drinks it and lets you through for good.",
                  alt_flag=0x2A6)],           # FLAG_GOT_TEA stays set after the guard consumes the item
    (3, 30): [Req("key_item", POKE_FLUTE,
                  "A Snorlax blocks Route 12 — you need the Poké Flute (Mr. Fuji in Lavender Town, after rescuing him from the Pokémon "
                  "Tower: quest('pokemon_tower') then quest('poke_flute')), then face the Snorlax, press A and answer YES.",
                  alt_flag=0x253)],           # FLAG_WOKE_UP_ROUTE_12_SNORLAX
    (3, 34): [Req("key_item", POKE_FLUTE,
                  "A Snorlax blocks Route 16 — you need the Poké Flute (Mr. Fuji, Lavender Town: quest('poke_flute')).",
                  only_exits=("South",))],    # it blocks the lower road to Route 17; Celadon (East) and the Fly house (west end, past the Cut tree) are fine
    (3, 8): [Req("hm", "Surf", "Cinnabar Island is across the sea: teach Surf (HM03 from the Safari "
                 "Zone — quest('surf')) to a Pokémon, then use_hm('Surf') / go_to.",
                 alt_flag=0x898)],           # FLAG_VISITED_CINNABAR: once you have been there (Fly lands you on it) the island is reachable
    (1, 95): [Req("hm", "Surf", "The Power Plant is across Route 10's water — you need Surf (quest('surf')).")],
    (3, 37): [Req("hm", "Surf", "Route 19 is open water — you need Surf.")],
    (3, 38): [Req("hm", "Surf", "Route 20 is open water — you need Surf.")],
    (3, 39): [Req("hm", "Surf", "Route 21 is open water south of Pallet — you need Surf.")],
    (3, 40): [Req("hm", "Surf", "Route 21 is open water south of Pallet — you need Surf.")],
    (1, 83): [Req("hm", "Surf", "Seafoam Islands needs Surf (and Strength for its boulders).")],
    (1, 39): [Req("hm", "Strength", "Victory Road's boulders need Strength (HM04 — quest('strength')).")]
             + [Req("hm", "Fly", _FLY_HINT, alt_flag=0x899)],
    (3, 35): [Req("key_item", BICYCLE, "Route 17 is the Cycling Road: you need the Bicycle (quest('bike'): the Fan Club's voucher in Vermilion, then the Cerulean Bike Shop), and Route 16's Snorlax "
                  "must be woken too. Fuchsia needs neither: walk south from Lavender down Routes 12-15 (quest('snorlax') first).")],
    (3, 42): [Req("badges", 8, "Route 23's checkpoints only let you through with all 8 badges.")],
}


# Saffron's Gym and the Copycat's house have a Rocket grunt on the doorstep until Silph Co. is cleared (FLAG_HIDE_SAFFRON_ROCKETS 0x3E, set when Giovanni's 11F scene ends):
# a watched run walked to the Gym door over and over, read "Sabrina's gym is next", and bumped the grunt.
_SILPH_FIRST = ("a Rocket grunt blocks its door until Silph Co. is cleared (Giovanni beaten on 11F) — quest('silph_co'): it trains the team on the building's Rocket trainers first "
                "and goes for your rival (7F) and Giovanni once the party is strong enough.")
MAP_GATES[(14, 3)] = [Req("flag", 0x3E, "Saffron City Gym (Sabrina) is shut: " + _SILPH_FIRST)]
MAP_GATES[(14, 0)] = [Req("flag", 0x3E, "The Copycat's house is shut: " + _SILPH_FIRST)]

# The S.S. Anne sails once you leave it with HM01 Cut (FLAG_HIDE_SS_ANNE 0x087): its decks are gone for good, and a trip there only bumps into the harbor sailor.
_SAILED = Req("flag_clear", 0x087, "The S.S. Anne has sailed — it is gone for good (HM01 Cut came from its Captain). Nothing more to do aboard.")
for _ship in ((1, 4), (1, 5), (1, 6), (1, 7), (1, 8), (1, 9), (1, 10), (1, 11)):
    MAP_GATES.setdefault(_ship, []).append(_SAILED)

# Sevii places the story opens: Mt. Ember's Ruby Path (the Rockets at its mouth), the Rocket Warehouse on Five Isle Meadow (both passwords) and Ruin Valley's Dotted Hole (Cut on the braille door).
# Icefall Cave's lower floor and back room are crossed by falling through cracked ice, which only quest('icefall_cave') knows how to do.
MAP_GATES[(1, 103)] = [Req("flag", 0x089, "Two Rockets guard the Ruby Path's entrance on Mt. Ember — quest('sevii_ruby') gets past them.")]
for _ice in ((1, 112), (1, 113)):
    MAP_GATES[_ice] = [Req("flag", 0x08E, "Icefall Cave's lower floor is crossed by falling through cracked ice — quest('icefall_cave') does it.")]
MAP_GATES[(1, 114)] = [Req("flag", 0x2D6, "The Rocket Warehouse is locked behind two passwords — quest('sevii_sapphire') learns them and opens it (after quest('icefall_cave')).")]
MAP_GATES[(1, 115)] = [Req("flag", 0x2E3, "The Dotted Hole is sealed until its braille door is opened with Cut — quest('sevii_sapphire') does it (after quest('icefall_cave')).")]

# A gate on one REGION of a split map (node = (bank, id, region)): Route 16's west end, past the Cycling Road gate house, is only reachable through its door, and the guard's
# trigger tiles turn a walker back without the Bicycle (Route16_NorthEntrance_1F scripts: NeedBikeTrigger*). Six bikers, the road down to Route 17 and the Fly-house side road lie there.
REGION_GATES = {(3, 34, "2"): [Req("key_item", BICYCLE, "Route 16's west end (the six bikers, the way down to the Cycling Road) lies past a gate house whose guard turns you back on foot: "
                                  "you need the Bicycle (quest('bike'): the Fan Club's voucher in Vermilion, then the Cerulean Bike Shop).")]}

# A Snorlax crossing inside a split map: held to that map's wake flag (the flute alone is not enough — the Snorlax has to have been woken: quest('snorlax')).
SNORLAX_REQ = {(3, 30): Req("flag", 0x253, "Route 12's Snorlax is still asleep on the pier — the road to Fuchsia runs over it: wake it with the Poké Flute (quest('snorlax'); "
                             "the flute comes from Mr. Fuji, quest('poke_flute')).", alt_flag=0x253),
                 (3, 34): Req("flag", 0x080, "Route 16's Snorlax is still asleep at (31,13), plugging the road to the Cycling Road's gate house: wake it with the Poké Flute "
                              "(quest('snorlax_16')).", alt_flag=0x080)}      # FLAG_HIDE_ROUTE_16_SNORLAX is set when its wake-up fight starts

_STEP_HM = {"cut": Req("hm", "Cut", "A Cut tree blocks the way: you need a Pokémon that knows Cut (quest('cut'))."),
            "surf": Req("hm", "Surf", "The way crosses water: you need a Pokémon that knows Surf (quest('surf')).")}


def all_reqs() -> tuple:
    """Every distinct requirement a road can be held to (map, region, Snorlax and Cut / Surf crossings), in a fixed order: what a cached "that road is shut" answer depends on."""
    rows = [r for reqs in (*MAP_GATES.values(), *REGION_GATES.values()) for r in reqs] + [*SNORLAX_REQ.values(), *_STEP_HM.values()]
    return tuple(dict.fromkeys(rows))


def unmet_gates(route, satisfied) -> list[tuple[int, Req]]:
    """[(step index, Req)] for every step of `route` that enters a gated map whose requirement
    `satisfied(req)` rejects. `route` is route_to()'s step list (dest node = step[2])."""
    out = []
    steps = list(route or [])
    for i, step in enumerate(steps):
        if step[0] in _STEP_HM:                              # a Cut-tree / water crossing inside a map: the HM is the requirement
            req = _STEP_HM[step[0]]
            if not satisfied(req):
                out.append((i, req))
        dest = tuple(step[2][:2])
        if step[0] == "snorlax" and dest in SNORLAX_REQ and not satisfied(SNORLAX_REQ[dest]):
            out.append((i, SNORLAX_REQ[dest]))
        for req in REGION_GATES.get(tuple(step[2][:3]), []):
            if not satisfied(req):
                out.append((i, req))
        for req in MAP_GATES.get(dest, []):
            if req.only_exits and _exit_direction(steps, i) not in req.only_exits:
                continue
            if not satisfied(req):
                out.append((i, req))
    return out


def _exit_direction(steps, i):
    """The direction of the seamless connection the route leaves the map by after entering it at step i (Cut-tree steps inside the map are skipped), or None when
    it goes into a building next or the route ends there."""
    for step in steps[i + 1:]:
        if step[0] == "cut":
            continue
        return step[1] if step[0] == "connection" else None
    return None
