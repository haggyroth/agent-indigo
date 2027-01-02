"""Navigation skills: A* walk_to, cross-map go_to / go_to_map routing,
warp crossing, the travel-battle handler, and the gym-leader challenge.
Deterministic code driving the emulator; the LLM only picks the intent.
See agent.lm_studio_client.AgentClient (which inherits NavMixin)."""

import logging

from rich.console import Console

from agent.skills.base import log_once
from knowledge.distance import PLATEAU_CENTER
from knowledge.gym_pads import SABRINA_PADS, SAFFRON_GYM
from knowledge.navigation import MAP_NAMES, nearest_mart
from knowledge.places import find_place, normal, place_name, similar_places
from knowledge.travel_rules import PC_TOWNS, no_walk_reason
from game.constants import FLAG_SYS_ON_CYCLING_ROAD
from game.menu import step_off_sign
from game.state import can_battle, wiped_out

FLAG_B_DASH = 0x82F                      # FLAG_SYS_B_DASH: the Running Shoes (Oak's Aide, Pewter City)
console = Console()
logger = logging.getLogger(__name__)


SURF_TRIES = 3                 # crossings one walk may start
CLEAR_TRIES = 8                # trees / rocks one walk may clear on its way (Kindle Road stacks three rocks in a row)
APPROACH_ROUNDS = 3              # walks to the tiles beside a target, again while boulders are still being moved out of the way
_ICE_MAPS = frozenset({(1, 110), (1, 111), (1, 112), (1, 113)})     # Four Island's Icefall Cave: slippery ice and thin ice that cracks


class NavMixin:
    nuzlocke = None        # a live NuzlockeRun (agent.nuzlocke) in a Nuzlocke run; class default for runs without one
    # go_to stall detection: consecutive travel calls that end at the same map
    # without arriving. The "call go_to again" resume message loops the agent
    # forever when the path is story-gated (e.g. the Pewter guard shuffles it back,
    # which reads as progress), so after a few we return actionable guidance.
        # Team-building: while travelling with a small team, go_to stops ONCE on a wild
    # new-species encounter so the model can catch it (instead of auto-fleeing past
    # everything). This flag makes that offer once-per-battle so re-issuing go_to
    # skips it rather than re-offering forever. Reset when back in the overworld.


    def _surfing(self) -> bool:
        return bool(self.reader.is_surfing())

    def _npc_tiles(self) -> set:
        """Grid coords of on-screen NPCs (loaded object events, excluding the
        player and invisible ones) so walk_to can path around them. Only nearby
        NPCs are loaded; far ones aren't in gObjectEvents."""
        from game.constants import Addr
        tiles = set()
        try:
            for i in range(Addr.OBJECT_EVENT_COUNT):
                b = Addr.OBJECT_EVENTS + i * Addr.OBJECT_EVENT_STRIDE
                flags0 = self.mgba.read8(b)
                if not (flags0 & 1):            # not active
                    continue
                if self.mgba.read8(b + 2) & 1:  # isPlayer
                    continue
                if (self.mgba.read8(b + 1) >> 5) & 1:  # invisible
                    continue
                x = self.mgba.read16(b + 0x10)
                y = self.mgba.read16(b + 0x12)
                x = x - 65536 if x >= 32768 else x
                y = y - 65536 if y >= 32768 else y
                tiles.add((x - Addr.OBJECT_COORD_OFFSET, y - Addr.OBJECT_COORD_OFFSET))
        except Exception as e:
            # Don't let a read hiccup crash pathfinding, but surface it — an empty
            # NPC set silently degrades walk_to into pathing THROUGH NPCs, which
            # otherwise masquerades as a mysterious "blocked" stall (#73).
            console.log(f"[dim]NPC read failed ({e}); pathing without NPC avoidance[/]")
        return tiles

    def _stored_species(self) -> set:
        """Species already in the PC boxes (for the catch policy); empty when unreadable."""
        try:
            return self.reader.read_stored_species()
        except Exception:
            return set()

    _MOVE_DELTA = {"Up": (0, -1), "Down": (0, 1), "Left": (-1, 0), "Right": (1, 0)}

    def _settle_spin(self) -> None:
        """Wait out an arrow-tile slide: tick until the player's tile has not changed for a few checks (max ~2 s)."""
        last, still = tuple(self.reader.read_player_pos()), 0
        for _ in range(40):
            self.mgba.tick(5)
            now = tuple(self.reader.read_player_pos())
            still = still + 1 if now == last else 0
            last = now
            if still >= 3:
                return

    def _cut_tree_tiles(self, w: int, h: int) -> set:
        """Cut trees on THIS map (loaded object events with the tree graphic). They are objects, so _npc_tiles lists them too —
        which made walk_to treat a tree like a talkable NPC and ping-pong between two of them (Route 8's fenced grass)."""
        from game.constants import Addr
        out = set()
        for read in ("read_objects_by_gfx", "read_map_objects_by_gfx"):      # loaded ones + the map's templates: a tree far off screen is not spawned, yet it still blocks the road
            try:
                out |= {(x, y) for x, y in getattr(self.reader, read)([Addr.OBJ_GFX_CUT_TREE]) if 0 <= x < w and 0 <= y < h}
            except Exception:
                pass
        return out

    def _rock_tiles(self, w: int, h: int) -> set:
        """Rock Smash rocks on THIS map that are still in place — only when the party can smash them: a rock nobody can break is just a wall."""
        from game.constants import Addr
        if not (self._party_knows(249) and self._has_hm_badge("Rock Smash")):
            return set()
        try:
            return {(x, y) for x, y in self.reader.read_map_objects_by_gfx([Addr.OBJ_GFX_ROCK_SMASH]) if 0 <= x < w and 0 <= y < h}
        except Exception:
            return set()

    def _edge_ok(self):
        """edge_ok(a, b) for the path finder on the current map: bridge decks are joined by their ramps only, and a one-sided edge is a wall from that side."""
        from game.tilemap_reader import deck_step_ok
        deck = deck_step_ok(self.tilemap.decks, self.tilemap.ramps)
        side = getattr(self.tilemap, "side_ok", None)
        return (lambda a, b: deck(a, b) and side(a, b)) if side else deck

    def _cut_through(self, start, goal, grid, w, h, npcs, blocked, trees, rocks=frozenset()) -> str:
        """The only route to `goal` runs THROUGH Cut tree(s) / breakable rock(s)? '' = no, 'needs_cut' = a tree is in the way and we cannot Cut,
        'cut' = we walked up to the first obstacle on that route and cleared it (the caller replans)."""
        from game.pathfinding import find_path
        if not (trees or rocks):
            return ""
        obstacles = trees | rocks
        others = npcs - obstacles

        def passable(x, y):
            return (x, y) == goal or (x, y) in obstacles or (grid[y][x] and (x, y) not in others and (x, y) not in blocked)
        # Plan like walk_to does — ledge hops and elevation included. Without them Route 9's grass (a ledge hop east of the tree) read as
        # "no path" even though a Cut tree was the only thing in the way: grind() then walked the whole map back and forth to it.
        path = find_path(start, goal, passable, w, h, ledge=lambda x, y: None if (x, y) in blocked else self.tilemap.ledge_dir(x, y),
                         edge_ok=self._edge_ok())
        if not path:
            return ""
        x, y = start
        for mv in path:
            dx, dy = self._MOVE_DELTA[mv]
            n = (x + dx, y + dy)
            if n in obstacles:
                break
            hop = 0 <= n[0] < w and 0 <= n[1] < h and not grid[n[1]][n[0]] and self.tilemap.ledge_dir(*n) == mv
            x, y = (x + 2 * dx, y + 2 * dy) if hop else n               # a ledge hop lands two tiles on
        else:
            return ""                                           # the route needs nothing cleared after all
        rock = n in rocks
        if not rock and not self._can_use_cut():
            return "needs_cut"
        if (x, y) != tuple(self.reader.read_player_pos()):
            self._walk_to(x, y)                                 # the tile in front of the tree (tree-free by construction)
            if tuple(self.reader.read_player_pos()) != (x, y):
                return ""
        label = "Rock Smash" if rock else "Cut"
        if not self._use_hm(label.lower()).startswith(f"Used {label}"):
            return ""
        blocked.discard(n)                                      # a walk that met the obstacle before it was loaded has marked the tile blocked: it is floor now (the Pewter Museum's tree)
        return "cut"

    def _press_on_tile(self, stand: tuple, face: str, yesno: bool = False, idle: bool = False, open_only: bool = False) -> bool:
        """Walk to `stand`, face `face`, press A, then clear the result (a 'press the switch?' YES/NO,
        or just text). With `open_only` it stops at that A: the caller reads the dialogue and answers its boxes."""
        from game.state import GameContext
        self._in_puzzle = True                   # the walk to the tile must not start another puzzle
        try:
            for _ in range(6):                   # a battle interrupts the walk: these are short scripted walks
                self._walk_to(*stand)            # (a gym trainer by the switches, a wild mon indoors) — play it
                if self.reader.read_player_pos() == stand:      # as plain transport (flee / auto-fight), resume
                    break
                if self.reader.detect_context() == GameContext.IN_BATTLE:
                    if self._handle_travel_battle("the puzzle tile", mode="flee"):
                        break                    # couldn't clear it on autopilot: the quest hands it to the model
        finally:
            self._in_puzzle = False
        if self.reader.read_player_pos() != stand:
            return False
        self.mgba.tap(face)
        self.mgba.tick(8)
        self.mgba.tap("A")
        self.mgba.tick(30)
        if open_only:
            return True
        if idle:
            # A switch/statue script (the Mansion): text, then 'Press it?' (the cursor starts on YES), then the result.
            # The cursor already stands on YES, so there is nothing to probe for: press A until the script ends.
            for _ in range(10):
                if not self.reader.script_running() or self.reader.detect_context() == GameContext.IN_BATTLE:
                    break
                self.mgba.tap("A")
                self.mgba.tick(30)
        elif yesno or self._menus.choice_live():
            for _ in range(4):
                if self._menus.choice_live():
                    self._menus.answer_prompt("yes")
                    break
                self.mgba.tap("A")
                self.mgba.tick(20)
        self._advance_to_control(tries=20)
        return True

    def _solve_puzzle_tiles(self, start, goal, grid, w, h, npcs, blocked) -> bool:
        """The route exists only if a puzzle tile is used: a Silph Co. card-key door (face it + A; needs
        the Card Key) or a Pokémon Mansion statue switch (A -> YES flips every barrier). Tile positions
        come from the decomp (knowledge/puzzle_tiles.py); the live (EWRAM) map then shows the result.
        Returns True if it acted (caller replans)."""
        from game.pathfinding import find_path
        from knowledge.puzzle_tiles import PUZZLE_TILES
        tiles = PUZZLE_TILES.get(self.reader.read_current_map())
        if not tiles:
            return False
        from knowledge.mansion_data import FLOORS as _MANSION
        if tuple(self.reader.read_current_map()) in _MANSION:     # the Mansion's floors + one switch are a search of their own
            return self._mansion_walk(goal)
        step = {"Up": (0, -1), "Down": (0, 1), "Left": (-1, 0), "Right": (1, 0)}

        def passable(extra):
            return lambda x, y: (x, y) == goal or (
                (grid[y][x] or (x, y) in extra) and (x, y) not in npcs and (x, y) not in blocked)

        doors = {(x, y) for x, y, k in tiles if k == "cardkey"}
        if doors:
            clusters, seen = [], set()
            for d in doors:
                if d in seen:
                    continue
                comp, stack = set(), [d]
                while stack:
                    t = stack.pop()
                    if t in comp or t not in doors:
                        continue
                    comp.add(t)
                    stack += [(t[0] + dx, t[1] + dy) for dx, dy in step.values()]
                seen |= comp
                clusters.append(comp)
            best = None
            for cl in clusters:
                pth = find_path(start, goal, passable(cl), w, h)
                if pth and (best is None or len(pth) < len(best[0])):
                    best = (pth, cl)
            if best:
                pth, cl = best
                x, y = start
                for mv in pth:
                    dx, dy = step[mv]
                    if (x + dx, y + dy) in cl:
                        return self._press_on_tile((x, y), mv)
                    x, y = x + dx, y + dy
        switches = sorted(((x, y) for x, y, k in tiles if k == "switch"),
                          key=lambda t: abs(t[0] - start[0]) + abs(t[1] - start[1]))
        for sx, sy in switches:
            for face, (dx, dy) in (("Up", (0, 1)), ("Down", (0, -1)), ("Left", (1, 0)), ("Right", (-1, 0))):
                nx, ny = sx + dx, sy + dy              # stand below the statue and face Up, etc.
                if 0 <= nx < w and 0 <= ny < h and grid[ny][nx] and (
                        (nx, ny) == tuple(start) or find_path(start, (nx, ny), passable(()), w, h)):
                    return self._press_on_tile((nx, ny), face, yesno=True, idle=True)
        return False

    def _engage_blocking_npc(self, start, goal, grid, w, h, npcs, blocked) -> bool:
        """The route to `goal` exists only THROUGH an NPC. Walk to the tile in front of
        the first NPC on that route, face it and press A (a trainer fights, a plain NPC
        talks / steps aside), then press through the dialogue. A battle is left on screen: it is the
        model's to play (it used to be fought on autopilot here, without a word to the model). Returns True
        if it acted (caller replans, or hands the battle back), False if there's no such NPC-only route."""
        from game.pathfinding import find_path
        from game.state import GameContext
        # Which single NPC is the real chokepoint? Clear each in turn and keep the ones whose
        # removal opens a route (a 2-wide corridor needs two NPCs, but removing either frees
        # it) — choosing the shortest such route, so we don't pick an NPC that merely stands
        # on the straight-line path while a way round it exists.
        best = None
        for n in npcs:
            pth = find_path(start, goal,
                            lambda x, y, n=n: (x, y) == goal or (
                                grid[y][x] and (x, y) not in blocked
                                and ((x, y) not in npcs or (x, y) == n)),
                            w, h)
            if pth and (best is None or len(pth) < len(best[0])):
                best = (pth, n)
        if best is None:
            return False
        path, npc = best
        step = {"Up": (0, -1), "Down": (0, 1), "Left": (-1, 0), "Right": (1, 0)}
        x, y = start
        for mv in path:
            dx, dy = step[mv]
            if (x + dx, y + dy) == npc:
                break
            x, y = x + dx, y + dy
        else:
            return False
        stand = (x, y)                       # tile in front of the NPC
        face = mv
        if stand != start:
            self._walk_to(*stand)
            if self.reader.read_player_pos() != stand:
                return False
        for _ in range(3):
            self.mgba.tap(face); self.mgba.tick(6)
            self.mgba.tap("A"); self.mgba.tick(20)
            if self.reader.detect_context() in (GameContext.IN_BATTLE, GameContext.DIALOG_OPEN):
                break
        self._advance_to_control(tries=30)       # stops at a battle
        return True

    def _blocker_battle(self, tx: int, ty: int) -> str:
        """walk_to's answer when a battle started on the way to (tx, ty): with whoever stood in the way, or with a trainer who saw us pass (which of the two cannot be told apart here)."""
        from game.constants import Addr
        at = tuple(self.reader.read_player_pos())
        if self.mgba.read32(Addr.BATTLE_TYPE_FLAGS) & Addr.BATTLE_TYPE_TRAINER:
            return (f"A TRAINER battle started at {at}: they saw you or stood in the way to ({tx},{ty}) (you can't flee it). Win it with use_move / switch_pokemon / use_item, "
                    "then continue where you were going.")
        return f"A wild battle started while walking (at {at})."

    def _has_water(self, grid, surf_grid, w: int, h: int) -> bool:
        """Does the Surf grid differ from the walking grid by REAL water (not just elevation-1 floor — Victory Road's pits and ledges read that way)? Without it a boulder-cut-off target in a cave
        sent walk_to off to "Couldn't start Surf — no reachable shore" 27 times in the last runs, a diagnosis that pointed the model at the wrong cause."""
        try:
            checked = 0
            for y in range(h):
                for x in range(w):
                    if surf_grid[y][x] and not grid[y][x]:
                        t = self.tilemap.read_tile(x, y)
                        if t is not None and t.is_water:
                            return True
                        checked += 1
                        if checked > 400:
                            return True               # a big diff and no verdict: keep the old behaviour
            return False
        except Exception:
            log_once("nav._has_water", "nav._has_water: tolerated failure (assuming water)")
            return True

    def _walk_to_tool(self, tx: int, ty: int) -> str:
        """The model-facing walk_to: reject a tile outside the current map with the real size instead of handing a
        nonsense goal to A* (internal callers use _walk_to directly — they may aim at edge/warp tiles)."""
        from game.state import GameContext
        if self.reader.detect_context() == GameContext.IN_BATTLE:
            return "You're in a battle, so you can't walk: use_move / switch_pokemon / catch / flee_battle first, then walk_to again."
        self.tilemap.refresh()              # the cache only follows map changes between agent steps; a tool called right after another that left a building has the old size
        w, h = getattr(self.tilemap, "_width", None), getattr(self.tilemap, "_height", None)
        if w and h and not (0 <= tx < w and 0 <= ty < h):
            return (f"({tx},{ty}) is outside this map — valid tiles are x 0-{w - 1}, y 0-{h - 1}. "
                    "Use go_to / go_to_map to leave the map.")
        held = self._pokemon_balls_seen()
        if (tx, ty) in held and self._approach_adjacent(tx, ty):
            x, y = self.reader.read_player_pos()
            return f"Arrived at ({x},{y}), next to the Poké Ball at ({tx},{ty}): it holds a {held[(tx, ty)]}, not an item."
        if (tx, ty) in self._balls_seen():                  # an item ball is solid: walk up to it, and say what takes it
            if self._approach_adjacent(tx, ty):
                x, y = self.reader.read_player_pos()
                return f"Arrived at ({x},{y}), next to the item ball at ({tx},{ty}) — pick_up_items() collects it."
            return self._with_reason(f"Stopped at {tuple(self.reader.read_player_pos())} while heading to ({tx},{ty}).", (tx, ty), solid=True)
        door = self._doorway_that_works((tx, ty))
        if door != (tx, ty):
            return f"({tx},{ty}) is part of a doorway but does nothing; its working tile is ({door[0]},{door[1]}). {self._walk_to(*door)}"
        out = self._walk_to(tx, ty)
        if tuple(self.reader.read_current_map()) == SAFFRON_GYM and (tx, ty) in SABRINA_PADS and tuple(self.reader.read_player_pos()) == SABRINA_PADS[(tx, ty)]:
            x, y = SABRINA_PADS[(tx, ty)]
            return f"You stepped on the teleport pad at ({tx},{ty}); it took you to ({x},{y})."        # (it read "Stopped at …", as if the walk had failed)
        return self._with_reason(out, (tx, ty))

    def _pokemon_balls_seen(self) -> dict:
        try:
            return self.reader.read_pokemon_balls()
        except Exception:
            return {}

    def _balls_seen(self) -> set:
        try:
            return {tuple(b) for b in self.reader.read_item_ball_tiles()}
        except Exception:
            return set()

    def _with_reason(self, result: str, target: tuple, solid: bool = False) -> str:
        """A walk that did not get there, with what is in the way (agent.obstacles) — a bare "Stopped at (10,6)" had the model walk round the same boulder until its budget ran out."""
        if not result.startswith(("No walkable path", "Stopped at")):
            return result
        from game.state import GameContext
        if self.reader.detect_context() == GameContext.IN_BATTLE:
            return self._blocker_battle(*target)              # nothing is in the way: the battle stopped the walk
        why = self._blocked_why(target, solid)
        return result.replace("the target may be blocked or off this map.", "the way is blocked.") + f" Why: {why.text}." if why else result

    def _blocked_why(self, target: tuple, solid: bool = False):
        """agent.obstacles' answer for `target` from where we stand now, the people on screen included; None when the way looks open or the map cannot be read."""
        from agent.obstacles import Survey
        try:
            self.tilemap.refresh()
            return Survey(self.reader, self.tilemap, people=self._npc_tiles() - self._balls_seen()).why(target, solid=solid)
        except Exception:
            log_once("nav._blocked_why", "nav._blocked_why: could not work out what is in the way (ignored)")
            return None

    def _doorway_that_works(self, tile: tuple) -> tuple:
        """`tile`, or the working tile of its doorway when `tile` is in the map's warp list but the game never warps from it."""
        try:
            warps = set(self.tilemap.read_warps())
            if tile not in warps or self.tilemap.is_real_warp(*tile) or not any(self.tilemap.is_real_warp(*w) for w in warps):
                return tile
            return tuple(self._warp_exit_tile(tile))
        except Exception:
            log_once("nav._doorway", "nav._doorway_that_works: could not read the doorway (walking to the tile as given)")
            return tile

    # Floors where every step must be exact (boulders pushed one tile, switches, card-key doors, spinners, ice): never run there.
    _NO_RUN_MAPS = frozenset({(1, 39), (1, 40), (1, 41), (1, 83), (1, 84), (1, 85), (1, 86), (1, 87)})        # Victory Road 1F-3F, Seafoam Islands 1F-B4F

    def _can_run(self, here) -> bool:
        """Hold B while walking? Only with the Running Shoes (FLAG_SYS_B_DASH), on foot (a bike or Surf ignore it), off the puzzle floors, and unless USE_RUNNING_SHOES=false."""
        from config import USE_RUNNING_SHOES
        from knowledge.map_dims import RUN_ALLOWED
        from knowledge.puzzle_tiles import PUZZLE_TILES
        if not USE_RUNNING_SHOES or not hasattr(self.mgba, "run_step") or tuple(here[:2]) not in RUN_ALLOWED:      # indoors B does nothing: a press is half a step, and walking reads as "stuck"
            return False
        if tuple(here[:2]) in self._NO_RUN_MAPS or tuple(here[:2]) in PUZZLE_TILES or self._in_puzzle:
            return False
        try:
            return bool(self.reader.read_flag(FLAG_B_DASH)) and not self.reader.is_biking() and not self._surfing()
        except Exception:
            return False

    def _walk_to(self, tx: int, ty: int) -> str:
        """Deterministically walk the player to tile (tx, ty) on the current map
        via A* over the tilemap. Replans if a step is unexpectedly blocked and
        stops if the map changes (walked onto a warp/edge).

        Blocked-tile learning: the ROM tile passability can't see everything that
        stops a step — a solid object event, a ledge (one-way), a cut tree, an NPC
        that just moved. When a tap doesn't change our position, we mark the tile
        we tried to enter as blocked and replan AROUND it, instead of re-planning
        the identical path and stalling (the Viridian Forest / ledge stall)."""
        from game.pathfinding import find_path, find_path_spin
        from game.state import GameContext
        if getattr(self.reader, "is_biking", lambda: False)() and self.reader.detect_context() == GameContext.OVERWORLD \
                and not self.reader.read_flag(FLAG_SYS_ON_CYCLING_ROAD):         # on the Cycling Road the game refuses to let you off (and the dismount attempt left the Start menu open)
            self._use_bicycle()          # the step logic assumes one tile per press: a bike covers two and overshoots targets / walks into doors (live-verified)
        # A lingering post-battle / dialog / heal-fade state (DIALOG_OPEN / TRANSITIONING
        # / IN_MENU) absorbs the D-pad, so A* taps can't move the player and walk_to
        # stalls in place — the Poké Center exit and Mt. Moon post-trainer-battle stalls
        # (a beaten trainer's "…I lost!" line, or a warp fade, left control un-returned).
        # Regain real overworld control first: A advances dialog/text and waits out a fade.
        if self.reader.detect_context() not in (GameContext.OVERWORLD, GameContext.IN_BATTLE):
            if self._advance_to_control(tries=12, stop_at_question=True) == GameContext.IN_BATTLE:
                return f"A battle started before walking (at {self.reader.read_player_pos()})."
        start_map = self.reader.read_current_map()
        warps = set(self.tilemap.read_warps())
        blocked: set[tuple[int, int]] = set()   # tiles a step failed to enter
        saw_path = False                        # ever found a route this call?
        npc_tried = False                       # already engaged a blocking NPC this call
        surf_tried = 0                          # times Surf was started (or tried) this call: a way can cross water, land and water again (Five Isle Meadow, Berry Forest)
        surf_failed = ""                        # why, when it did not start: reported only if no other way (rock, boulder) is found either
        puzzle_tries = 0                        # card-key door / mansion switch uses this call
        cut_tries = 0                           # Cut trees opened this call
        push_tries = 0                          # Strength pushes made this call to open a way
        for _attempt in range(16):
            self.tilemap.refresh()
            grid, w, h = self.tilemap.passable_grid(surf=self._surfing())
            if grid is None:
                self.mgba.tick(15)              # map still loading — settle & retry
                continue
            px, py = self.reader.read_player_pos()
            # Just after a warp the new map hasn't finished loading, so refresh()
            # can still hold the PREVIOUS map's grid — on which the player's real
            # position is out of bounds. Don't pathfind on a stale grid (that made
            # walk_to give up with a bogus "no path" the instant it entered a new
            # area, e.g. warping into Viridian Forest); let it settle and re-read.
            if not (0 <= px < w and 0 <= py < h):
                self.mgba.tick(15)
                continue
            if self._question_up():                 # a solver below (talk to the NPC in the way, cut, push) would answer it
                return self._question_message()
            if (px, py) == (tx, ty):
                # On a door/stairs tile, stepping onto it isn't enough — you have to
                # step through (usually Down, the exit direction). Nudge each way, but
                # WAIT for the warp: it starts a screen fade and the map changes ~30
                # frames later, so checking immediately abandons an in-progress warp
                # (which left the agent needing a second go_to to leave a Poké Center).
                if (tx, ty) in warps:
                    # A staircase / arrow mat fires on ITS direction (East / West for the Dept. Store's stairs): Down first stepped off it, the replan stepped back on, and
                    # that D / U shuffle ran about twenty times per floor before a probe found the side.
                    first = self.tilemap.warp_press(tx, ty)
                    for mv in ([first] if first else []) + [d for d in ("Down", "Left", "Right", "Up") if d != first]:
                        self.mgba.tap(mv)
                        warped = False
                        for _ in range(12):
                            self.mgba.tick(6)
                            if self.reader.read_current_map() != start_map:
                                self._settle_after_warp()
                                nb, ni = self.reader.read_current_map()
                                return (f"Exited through ({tx},{ty}) to {place_name((nb, ni))} "
                                        f"at {self.reader.read_player_pos()}.")
                            if self.reader.read_player_pos() != (tx, ty):
                                warped = True   # nudged off the warp — wrong direction
                                break
                        if warped:
                            break   # got nudged off; replan back onto the warp
                    else:
                        return f"Arrived at ({tx},{ty})."
                    continue   # got nudged off the warp; replan back onto it
                return f"Arrived at ({tx},{ty})."
            # Passable if floor, minus tiles occupied by loaded NPCs (route around
            # them). The goal itself is always allowed: door/stairs warp tiles sit
            # on "wall" tiles but are steppable-onto from a passable neighbour.
            npcs = self._npc_tiles()   # refresh each attempt — NPCs move
            avoid = self._walk_avoid or ()      # tiles a caller must not step on by accident (a gym's teleport pads)
            if isinstance(avoid, dict):         # {map: tiles}: only this map's (Silph Co.'s boss trigger tiles are on two floors)
                avoid = avoid.get(tuple(start_map), ())
            from knowledge.puzzle_tiles import PUZZLE_TILES as _PT
            on_puzzle_map = start_map in _PT       # barrier maps: a wall goal is really blocked
            boulders = self._boulders_seen()       # a boulder ON the goal is not the goal: it has to be pushed off first (the solver below), never bumped
            def _passable(x, y):
                if (x, y) == (tx, ty):
                    if (tx, ty) in boulders:
                        return False
                    # A goal wall that is NOT a door/warp is genuinely blocked (e.g. a closed barrier):
                    # report "no path" so the puzzle/NPC solvers can act, instead of bumping it forever.
                    return bool(grid[y][x]) or (tx, ty) in warps or not on_puzzle_map
                return grid[y][x] and (x, y) not in npcs and (x, y) not in blocked and (x, y) not in avoid
            # One-way ledges: A* may hop a ledge in its facing direction (Route 1's
            # downhill trap). Exclude any ledge a prior jump failed on (marked
            # blocked) so a mistimed hop replans instead of retrying forever.
            def _ledge(x, y):
                if (x, y) in blocked:
                    return None
                return self.tilemap.ledge_dir(x, y)
            edge_ok = self._edge_ok()
            spin_dirs = getattr(self.tilemap, "spin_map", dict)()
            spin = set(spin_dirs) - {(px, py), (tx, ty)}
            ice = getattr(self.tilemap, "ice_tiles", set)() if (start_map in _ICE_MAPS) else set()
            slides = spin | (ice - {(px, py), (tx, ty)})
            if start_map in _ICE_MAPS:                # a second step on thin ice drops the player a floor: walk round what is cracked
                blocked |= getattr(self.tilemap, "cracked_ice_tiles", set)() - {(px, py), (tx, ty)}
            expected = None                       # where each press should leave the player (only on a path through arrow tiles)
            path = None
            if self._surfing():
                # Stay ON the water until the goal: the union grid happily routes along a shore tile, and stepping onto land ends Surf mid-crossing (Route 10: the walk to the Power Plant
                # shore dropped the player on the north bank, then stopped with no path). Fall back to the union grid only when no water-only way exists.
                land, _lw, _lh = self.tilemap.passable_grid(surf=False)
                if land is not None:
                    path = find_path((px, py), (tx, ty), lambda x, y: _passable(x, y) and (not land[y][x] or (x, y) == (tx, ty)), w, h)
            if path is None:
                path = find_path((px, py), (tx, ty), (lambda x, y: _passable(x, y) and (x, y) not in slides) if slides else _passable,
                                 w, h, ledge=_ledge, edge_ok=edge_ok)     # arrow tiles and ice slide the player: avoid them while a way round exists
            if path is None and (tx, ty) not in boulders:
                # A hill: the way climbs stairs to raised ground and down again (Ruin Valley on Six Island). Only when the ground floor alone has no route.
                path = self._level_path((px, py), (tx, ty), w, h, npcs | blocked | set(avoid) | slides, _ledge, edge_ok)
            if path is None and (spin_dirs or ice) and (tx, ty) not in boulders:
                # No way round: the only route runs through the arrows (Rocket Hideout B3F) or across ice (Icefall Cave B1F). Plan with the slides simulated.
                planned = find_path_spin((px, py), (tx, ty), _passable, w, h, spin_dirs, getattr(self.tilemap, "spin_stops", set)(), ice=ice)
                if planned is not None:
                    path, expected = planned
            if path is None:
                # Could be a genuinely blocked target, or a transient (an NPC on
                # the only corridor, a not-yet-settled map). Settle and retry a few
                # times rather than bailing on the first None; report "no path" only
                # if we never found one across the whole attempt budget.
                # If the ONLY thing in the way is an NPC standing in a chokepoint (a
                # trainer in Mt. Moon's 2-wide B2F corridor), go talk to it / fight it
                # rather than reporting the target unreachable forever.
                trees = self._cut_tree_tiles(w, h)
                rocks = self._rock_tiles(w, h)
                # A way over dry land exists once the NPCs are ignored: the thing in the way is a person, not water. Surfing off to a far shore for it walked Route 13 to its east end and back
                # (one trainer stood in the corridor to the west edge); the NPC is dealt with below instead.
                land_open = find_path((px, py), (tx, ty), lambda x, y: (x, y) == (tx, ty) or (grid[y][x] and (x, y) not in avoid), w, h,
                                      ledge=_ledge, edge_ok=edge_ok) is not None
                if (not self._surfing() and surf_tried < SURF_TRIES and not self._surf_search and self._can_surf() and not land_open):
                    surf_tried += 1
                    sg, _w, _h = self.tilemap.passable_grid(surf=True)
                    # the goal itself is allowed, as on land: a door sits on a wall tile (Selphy's house, across the water from the resort's shore)
                    route = find_path((px, py), (tx, ty), lambda x, y: sg[y][x] or (x, y) == (tx, ty), w, h) if sg is not None and self._has_water(grid, sg, w, h) else None
                    if route:
                        self._surf_prefer = self._launch_spot((px, py), route, grid)
                        try:
                            res = self._use_hm("surf")    # only water in the way and we can Surf
                        finally:
                            self._surf_prefer = None
                        if self._surfing():
                            continue
                        if self.reader.detect_context() == GameContext.IN_BATTLE:      # met on the way to the shore: that is the news, not "no shore"
                            return self._blocker_battle(tx, ty)
                        surf_tried = SURF_TRIES           # it did not start: asking again from the same place changes nothing
                        # Surf did not start. The way may still be through a tree or a rock (Route 16's north road has water AND a Cut tree between): clear one only if that opens a route.
                        cr = self._cut_through((px, py), (tx, ty), grid, w, h, npcs, blocked, trees, rocks)
                        if cr == "cut":
                            cut_tries += 1
                            continue
                        if cr != "needs_cut":
                            surf_failed = res                 # not the last word: a rock or a boulder may be the real way (Sevault Canyon's pocket has both, beside water)
                if (trees or rocks) and cut_tries < CLEAR_TRIES:
                    cr = self._cut_through((px, py), (tx, ty), grid, w, h, npcs, blocked, trees, rocks)
                    if cr == "cut":
                        cut_tries += 1
                        continue
                    if cr == "needs_cut":
                        return (f"No walkable path from ({px},{py}) to ({tx},{ty}) — a Cut tree blocks the only way and nobody "
                                "in the party can Cut yet (HM01 + the Cascade Badge). Choose another target.")
                npcs = npcs - trees - rocks - boulders  # none of them is a talkable NPC: never "engage" it
                if puzzle_tries < 1 and not self._in_puzzle and self._solve_puzzle_tiles(
                        (px, py), (tx, ty), grid, w, h, npcs, blocked):
                    puzzle_tries += 1
                    continue
                if npcs and not npc_tried:
                    acted = self._engage_blocking_npc((px, py), (tx, ty), grid, w, h, npcs, blocked)
                    if self.reader.detect_context() == GameContext.IN_BATTLE:      # with the blocker, or met on the way to them
                        return self._blocker_battle(tx, ty)
                    if acted:
                        npc_tried = True
                        continue
                if push_tries < 12 and not self._in_puzzle and self._strength_step((px, py), (tx, ty), grid, w, h, npcs, warps):
                    push_tries += 1
                    continue
                self.mgba.tick(8)
                continue
            saw_path = True
            if self.reader.detect_context() == GameContext.DIALOG_OPEN:      # its Yes/No box can appear by itself, under a held direction
                if self.reader.trainer_approaching() and self._advance_to_control(tries=30) == GameContext.IN_BATTLE:
                    return f"A trainer saw you, and the battle started (at {self.reader.read_player_pos()})."
                return f"A dialog opened while walking (at {self.reader.read_player_pos()})."
            goal_wall = False                   # the step that failed was INTO the goal, and the goal is a wall / counter: no replan can get there
            run = expected is None and not spin_dirs and not ice and self._can_run(start_map)
            for step_i, mv in enumerate(path):
                before = self.reader.read_player_pos()
                # Gen III turn-vs-step: the FIRST press of a direction you aren't
                # facing only TURNS the character (no tile change); the second
                # steps. So press up to twice before deciding the tile is blocked —
                # otherwise every corner in the path reads as an obstacle.
                for _ in range(2):
                    if run:
                        self.mgba.run_step(mv)
                    else:
                        self.mgba.tap(mv)
                    if expected is not None:
                        self._settle_spin()          # an arrow slide ignores input until it ends
                    if self.reader.read_current_map() != start_map:
                        self._settle_after_warp()
                        nb, ni = self.reader.read_current_map()
                        return f"Entered {place_name((nb, ni))} at ({self.reader.read_player_pos()})."
                    # A wild encounter or NPC/script can interrupt mid-walk — stop
                    # and hand control back rather than mashing into a battle/dialog.
                    ctx = self.reader.detect_context()
                    if ctx == GameContext.IN_BATTLE:
                        return f"A wild battle started while walking (at {self.reader.read_player_pos()})."
                    if ctx == GameContext.DIALOG_OPEN:
                        if self.reader.trainer_approaching() and self._advance_to_control(tries=30) == GameContext.IN_BATTLE:
                            return f"A trainer saw you, and the battle started (at {self.reader.read_player_pos()})."      # nothing to decide in between
                        return f"A dialog opened while walking (at {self.reader.read_player_pos()})."
                    if ctx == GameContext.IN_MENU and self._question_up():
                        return self._question_message()
                    if self.reader.read_player_pos() != before:
                        break   # stepped
                if expected is not None and self.reader.read_player_pos() != before and tuple(self.reader.read_player_pos()) != expected[step_i]:
                    break                            # the slide ended somewhere else than planned: replan from here
                if getattr(self.mgba, "braking", False) is True and self.reader.read_player_pos() != before:
                    dx, dy = self._MOVE_DELTA.get(mv, (0, 0))
                    if tuple(self.reader.read_player_pos()) != (before[0] + dx, before[1] + dy):
                        break                        # a downhill press on a braked bike can carry two tiles: look again before the next one
                if self.reader.read_player_pos() == before:
                    # Two presses and still on the same tile → genuinely blocked
                    # (not just a turn): an obstacle the tilemap can't see (object
                    # event, ledge, cut tree). Mark it so the replan routes around
                    # it instead of retrying the identical path and stalling.
                    dx, dy = self._MOVE_DELTA.get(mv, (0, 0))
                    blocked.add((before[0] + dx, before[1] + dy))
                    # The planner always allows the GOAL tile, so a goal that is itself a wall (a Mart's counter: the clerk's customer stands in front of it) was replanned at on every attempt — 16
                    # attempts of two bumped presses each. When the failed step was into such a goal there is nothing to route around: stop next to it.
                    goal_wall = (before[0] + dx, before[1] + dy) == (tx, ty) and not grid[ty][tx] and (tx, ty) not in warps
                    break   # replan with the obstacle excluded
            else:
                continue    # full path walked without a block; loop re-checks arrival
            if goal_wall:
                break
        px, py = self.reader.read_player_pos()
        if (px, py) == (tx, ty):
            return f"Arrived at ({tx},{ty})."   # e.g. a warp target we couldn't step through
        if not saw_path:
            if surf_failed:
                return surf_failed
            hint = ""
            try:
                from knowledge.vr_data import FLOORS as _VR
                if tuple(self.reader.read_current_map()) in _VR:
                    hint = (" This is Victory Road: its barriers and cut-off pockets open with its boulder puzzles — quest('victory_road') plans every push (towards the Plateau), "
                            "and go_to plans the way back out.")
            except Exception:
                log_once("nav.walk_hint", "nav._walk_to: could not build the cave hint (ignored)")
            return (f"No walkable path from ({px},{py}) to ({tx},{ty}) — "
                    f"the target may be blocked or off this map.{hint}")
        return f"Stopped at ({px},{py}) while heading to ({tx},{ty})."

    def _launch_spot(self, start: tuple, route: list, land: list) -> tuple | None:
        """(shore tile, direction into the water) where `route` (moves over land and water from `start`) first leaves the land: the place to Surf from. The nearest water is often a
        pond that leads nowhere (Four Island: the way to the cave's lake starts at the far end of town)."""
        x, y = start
        for mv in route:
            dx, dy = self._MOVE_DELTA[mv]
            if not land[y + dy][x + dx]:
                return (x, y), mv
            x, y = x + dx, y + dy
        return None

    def _level_path(self, start, goal, w, h, closed, ledge, edge_ok):
        """A route that also uses raised ground, obeying the game's elevation rule; None when there is none (or the tilemap cannot say). `closed` = tiles not to step on."""
        from game.pathfinding import find_path
        try:
            raised, _w, _h = self.tilemap.passable_grid(surf=self._surfing(), levels=True)
        except TypeError:                                # a tilemap without heights
            return None
        if raised is None:
            return None
        step = self.tilemap.level_step_ok
        return find_path(start, goal, lambda x, y: (x, y) == goal or (raised[y][x] and (x, y) not in closed), w, h,
                         ledge=ledge, edge_ok=lambda a, b: edge_ok(a, b) and step(a, b))

    def _strength_step(self, start, goal, grid, w, h, npcs, warps) -> bool:
        """No walkable path, a Pokémon that knows Strength and loaded boulders: solve the floor as a push puzzle (knowledge.boulder_puzzle.solve, the Victory Road solver) and make the FIRST push,
        then the caller replans from the new boulder positions — the way the cave drivers work. True once a push was made (the player stands where the boulder was)."""
        from game.constants import Addr
        from knowledge.boulder_puzzle import Floor, solve
        if not (self._party_knows(70) and self._has_hm_badge("Strength")):
            return False
        boulders = {tuple(b) for b in self.reader.read_objects_by_gfx([Addr.OBJ_GFX_BOULDER]) if 0 <= b[0] < w and 0 <= b[1] < h}
        if not boulders:
            return False
        solid = {tuple(n) for n in npcs if tuple(n) not in boulders} - {tuple(goal)}           # an object ON the goal (an item ball) is what we are going to, not what is in the way
        rows = ["".join("." if grid[y][x] else "#" for x in range(w)) for y in range(h)]
        floor = Floor(rows, solid=solid, warps=[t for t in warps if tuple(t) != tuple(goal)])
        key = (tuple(self.reader.read_current_map()), tuple(start), tuple(goal), frozenset(boulders), frozenset(solid))
        if self._strength_failed is None:
            self._strength_failed = set()
        failed = self._strength_failed
        if key in failed:
            return False
        sol = solve(floor, start, boulders, goal=[goal], limit=60000)
        if not sol:                                                          # boulders up on raised ground (Ruin Valley): the ground floor alone cannot see them
            sol = self._solve_on_levels(solid, floor.warps, start, boulders, goal)
        if not sol or sol[0][0] != "push":
            failed.add(key)                                                  # an unsolvable floor is not searched again until something moves
            return False
        _kind, stand, direction = sol[0]
        self._in_puzzle = True
        try:
            needed = self._rocks_in_the_way(sol[:1], self._rock_tiles(w, h))
            if needed:                                                       # the solver counts a breakable rock as floor: break what the NEXT push needs gone (a later one may only be reachable after it), then replan
                rock = min(needed, key=lambda r: abs(r[0] - start[0]) + abs(r[1] - start[1]))
                return self._approach_adjacent(*rock) and self._use_hm("rock smash").startswith("Used Rock Smash")
            self._walk_to(*stand)
        finally:
            self._in_puzzle = False
        if tuple(self.reader.read_player_pos()) != tuple(stand):
            return False
        self.mgba.tap(direction)
        self.mgba.tick(8)
        self.mgba.tap("A")
        self.mgba.tick(40)
        self._answer_field_yes()                                             # "Do you want to use Strength?" the first time on a map
        self._advance_to_control(tries=20)
        if tuple(self.reader.read_player_pos()) == tuple(stand):
            self.mgba.hold(direction, 12)                                    # one step is 16 frames: a longer press would push twice
            self.mgba.tick(30)
        return True

    def _solve_on_levels(self, solid: set, warps, start: tuple, boulders: set, goal: tuple):
        from knowledge.boulder_puzzle import Floor, solve
        try:
            grid, w, h = self.tilemap.passable_grid(levels=True)
            elev = ["".join(format(self.tilemap.elevation[y][x], "x") for x in range(w)) for y in range(h)] if grid is not None else []
        except Exception:
            log_once("nav.level_boulders", "nav._strength_step: could not read the raised floor (ignored)")
            return None
        if grid is None:
            return None
        rows = ["".join("." if grid[y][x] else "#" for x in range(w)) for y in range(h)]
        return solve(Floor(rows, solid=solid, warps=warps, elev=elev), start, boulders, goal=[goal], limit=60000)

    def _rocks_in_the_way(self, sol: list, rocks: set) -> set:
        """Breakable rocks a push solution stands on or pushes over: the player's tile, the boulder's and the tile the boulder is pushed to."""
        needed = set()
        for step in sol:
            if step[0] == "push":
                (x, y), (dx, dy) = step[1], self._MOVE_DELTA[step[2]]
                needed |= {(x, y), (x + dx, y + dy), (x + 2 * dx, y + 2 * dy)} & rocks
        return needed

    @staticmethod
    def _facing_dir(px: int, py: int, tx: int, ty: int) -> str | None:
        """Button that turns the player from (px,py) to face the adjacent tile
        (tx,ty). None if not orthogonally adjacent."""
        if (tx, ty) == (px + 1, py): return "Right"
        if (tx, ty) == (px - 1, py): return "Left"
        if (tx, ty) == (px, py + 1): return "Down"
        if (tx, ty) == (px, py - 1): return "Up"
        return None

    def _approach_adjacent(self, tx: int, ty: int, cut: bool = True) -> bool:
        """Walk to a walkable tile orthogonally adjacent to (tx,ty) — used to stand
        next to a solid object (item ball) so we can face it and press A. Already-
        adjacent is success. Tries the nearest reachable neighbour. Returns whether
        we ended up adjacent."""
        self.tilemap.refresh()              # the cached grid is the previous map's after a warp inside the same agent step
        grid, w, h = self.tilemap.passable_grid()
        if not grid:
            return False
        px, py = self.reader.read_player_pos()
        neighbours = [(tx, ty - 1), (tx, ty + 1), (tx - 1, ty), (tx + 1, ty)]
        if (px, py) in neighbours:
            return True
        cand = [(nx, ny) for nx, ny in neighbours
                if 0 <= nx < w and 0 <= ny < h and grid[ny][nx]]
        if not cand:                             # it stands on raised ground (Ruin Valley): the tiles beside it are not ground floor either
            raised = self.tilemap.passable_grid(levels=True)[0]
            cand = [(nx, ny) for nx, ny in neighbours if 0 <= nx < w and 0 <= ny < h and raised and raised[ny][nx]]
        cand.sort(key=lambda t: abs(t[0] - px) + abs(t[1] - py))
        if self._can_surf() and not self._surf_active:
            # A swimmer / fisherman out on the water (Routes 19-21 hold ~19) has only water beside it: with Surf, stand on that water — walk_to surfs the way (#sweep)
            sg, _sw, _sh = self.tilemap.passable_grid(surf=True)
            if sg:
                wet = [(nx, ny) for nx, ny in neighbours if 0 <= nx < w and 0 <= ny < h and sg[ny][nx] and (nx, ny) not in cand]
                wet.sort(key=lambda t: abs(t[0] - px) + abs(t[1] - py))
                cand += wet
        moved = self._boulders_seen()
        for _ in range(APPROACH_ROUNDS):
            for nx, ny in cand:
                self._walk_to(nx, ny)
                if self.reader.read_player_pos() == (nx, ny):
                    return True
            after = self._boulders_seen()
            if after == moved:                   # nothing shifted: another round would only walk the same way
                break
            moved = after                        # a walk spent itself pushing boulders (Ruin Valley needs three pushes): from here the way may be open
        # The only tile beside it may be a Cut tree (Route 10's buried Super Potion): cut the tree, then stand where it was.
        for tree in [t for t in neighbours if cut and 0 <= t[0] < w and 0 <= t[1] < h and t in self._cut_tree_tiles(w, h)]:
            if self._approach_adjacent(*tree, cut=False) and self._use_hm("cut").startswith("Used Cut"):
                self._walk_to(*tree)
                if tuple(self.reader.read_player_pos()) == tree:
                    return True
        return False

    def _boulders_seen(self) -> frozenset:
        from game.constants import Addr
        read = getattr(self.reader, "read_objects_by_gfx", None)
        return frozenset(map(tuple, read([Addr.OBJ_GFX_BOULDER]))) if read else frozenset()

    _EDGE = {  # direction -> (border-cell generator, step button)
        "North": ("top",    "Up"),
        "South": ("bottom", "Down"),
        "West":  ("left",   "Left"),
        "East":  ("right",  "Right"),
    }

    _DIR_ALIAS = {"n": "North", "s": "South", "e": "East", "w": "West",
                  "north": "North", "south": "South", "east": "East", "west": "West",
                  "up": "North", "down": "South", "left": "West", "right": "East"}

    @staticmethod
    def _waypoint_kind(dest: str):
        """Fuzzy-match a destination string to a waypoint kind, or None. Substring
        based so 'Viridian Pokemart', 'Poke Mart', 'Pewter City Gym' all resolve."""
        if any(k in dest for k in ("pokemon center", "poke center", "pokecenter")) \
           or dest in ("pc", "center", "heal", "healing"):
            return "pokecenter"
        if "mart" in dest or dest in ("shop", "store"):
            return "mart"
        if "gym" in dest:
            return "gym"
        return None

    def _plateau_side(self) -> bool:
        """Is the player on the Indigo Plateau's side of Victory Road (the Plateau, the League, Route 23's north half) rather than south of the cave?"""
        from knowledge.map_graph import region_at
        cur = tuple(self.reader.read_current_map())
        if cur == (3, 9) or cur[0] == 13:
            return True
        if cur == (3, 42):
            try:
                return region_at(cur, *self.reader.read_player_pos()) == "0"
            except Exception:
                return False
        return False

    def _dest_name(self, destination: str) -> str:
        """`destination` as the model may read it: the place's name for an exact address ("map:12,7"), which go_to takes back; anything else as it is."""
        if not str(destination).startswith("map:"):
            return destination
        target, name = self._resolve_destination(destination)
        return name if target else destination

    def _resolve_destination(self, destination: str):
        """Resolve a go_to destination string to (target_map, name). Accepts a map
        name (exact/partial) or a waypoint (pokemon center / mart / gym, matched
        fuzzily), routing waypoints to the nearest such map from the current spot."""
        from knowledge.ferry import harbor_name
        from knowledge.map_graph import MAP_KIND, find_part, nearest_of_kind, node_for, part_name
        # normalise: lowercase, strip, drop accents (é→e) so "Poké Mart" matches.
        dest = str(destination).strip().lower().replace("é", "e").replace("è", "e")
        if dest.startswith("map:"):                  # an exact map, "map:<bank>,<id>" — a Center the heal trip picked itself (Centers have no names)
            parts = dest[4:].split(",")
            try:
                goal = tuple(int(v) for v in parts[:2])
            except ValueError:
                goal = ()
            if len(goal) == 2 and len(parts) == 3 and parts[2].strip():
                # "map:3,38,E": one REGION of a split map (Route 20's east sea is sealed from its west corridor) — travel and flight aim at that half, not whichever half is nearest
                region = parts[2].strip().upper() if parts[2].strip().isalpha() else parts[2].strip()
                return (*goal, region), part_name(goal, region)
            if len(goal) == 2:
                return goal, harbor_name(goal) or place_name(goal)
            return None, f"Unknown destination '{destination}'."
        # Region-qualify the start so routing off a split map (Route 2) is correct.
        bank, mid = self.reader.read_current_map()
        px, py = self.reader.read_player_pos()
        cur = node_for(bank, mid, px, py)
        if (part := find_part(destination)):                # 'Route 4 (the part around (60,8))': as this tool itself names one side of a split map
            return part, part_name(part[:2], part[2])
        named = find_place(destination)                     # a place's own name means that place; only "Mart", "Pokemon Center" and "gym" mean the nearest / next one
        if named:
            if MAP_KIND.get(named) == "gym":
                owed, shown = self._resolve_next_gym()
                if owed and tuple(owed[:2]) == named:
                    return owed, shown
            return named, harbor_name(named) or place_name(named)
        kind = self._waypoint_kind(dest)
        if kind == "gym":
            # Story-aware: the "gym" waypoint means the NEXT gym you owe, not the
            # nearest one. Nearest routed the agent back into a just-beaten gym, or
            # to Viridian's gym (locked until 7 badges), instead of onward (#92).
            return self._resolve_next_gym()
        if kind:
            if kind == "pokecenter":
                target_map = self._nearest_center(self._healer_kinds())
            else:
                found = self._nearest_open_mart(cur) if kind == "mart" else nearest_of_kind(cur, kind)
                target_map = found[0] if found else None
            if target_map is None:
                return None, f"No {dest} reachable from here."
            if MAP_KIND.get(target_map) == "home":
                return target_map, "your house in Pallet Town (Mom heals the party there; it has no Pokémon PC)"
            return target_map, place_name(target_map)
        words = normal(destination)
        part = [k for k in MAP_NAMES if words and words in normal(place_name(k))]        # 'Rock Tunnel', 'Museum': the first (ground) floor
        if part:
            return part[0], place_name(part[0])
        near = similar_places(destination)
        return None, f"Unknown destination '{destination}'." + (f" Did you mean: {', '.join(near)}?" if near else "")

    def _nearest_center(self, kinds):
        """The nearest map of `kinds` (map_graph.HEAL_KINDS to heal, ("pokecenter",) when it must have a nurse or a PC), or None."""
        from knowledge.map_graph import nearest_of_kind, node_for
        here = tuple(self.reader.read_current_map())
        # on Victory Road's far side the Plateau's Center is the near one: the reverse puzzle back out is the long way
        deep = here in ((1, 40), (1, 41)) and self._plateau_center_nearer()
        # the Plateau's Center is behind Victory Road's puzzles: not a Center to head for from the south
        skip = () if self._plateau_side() or deep else (PLATEAU_CENTER,)
        found = nearest_of_kind(node_for(*here, *self.reader.read_player_pos()), kinds, exclude=skip)
        return found[0] if found else None

    def _closed_by_gate(self, target) -> str:
        """The hint of the story gate no way from here gets round on the way to map `target` (Saffron without the Tea, the sea without Surf), or ''. For picking a place to go:
        a shop() that chose Saffron's Mart behind its gate only ever answered "Can't get to". A flight lands past the road's gates, so a town the party can fly to counts as a
        start too (from the Indigo Plateau the walk back is shut without Strength; Fly is not)."""
        from knowledge.fly_spots import FLY_LANDINGS
        from knowledge.map_graph import node_for, route_to

        def gate(node) -> str | None:            # None: no route from there at all
            route = route_to(node, tuple(target))
            return (self._respect_gates(node, tuple(target), route, set())[1] or "") if route else None
        try:
            cur = tuple(self.reader.read_current_map())
            why = gate(node_for(*cur, *self.reader.read_player_pos()))
            if why == "":
                return ""
            for town in self._fly_towns():
                if gate(node_for(*town, *FLY_LANDINGS[town])) == "":
                    return ""
            return why or ""
        except Exception:
            log_once("nav._closed_by_gate", "nav._closed_by_gate: tolerated failure (taken to be open)")
            return ""

    def _nearest_open_mart(self, cur):
        """nearest_mart, passing over the ones behind a gate. None open: the nearest, so that go_to says what it needs."""
        first = found = nearest_mart(cur)
        closed: list = []
        while found and self._closed_by_gate(found[0]):
            closed.append(found[0])
            found = nearest_mart(cur, exclude=closed)
        return found or first

    def _resolve_next_gym(self):
        """Resolve the 'gym' waypoint to the next gym the agent still owes — the
        first GYMS entry whose Leader isn't in gyms_beaten — routing to that gym's
        interior map. Story order (Brock→Misty→…→Giovanni) means Viridian's
        gym (locked until 7 badges) is never picked until it's actually next."""
        from knowledge.leafgreen_data import GYMS, GYM_MAP_LEADER
        from knowledge.readiness import FLAG_SILPH_DONE, SILPH_LOCKED
        beaten = set(self.ltm.data.get("gyms_beaten", []))
        nxt = next((g for g in GYMS if g["leader"] not in beaten), None)
        if nxt is None:
            return None, "All 8 Gym Leaders beaten — head to the Pokémon League (Route 22/23)."
        try:
            silph_done = bool(self.reader.read_flag(FLAG_SILPH_DONE))
        except Exception:
            silph_done = True
        if not silph_done and "Sabrina" not in beaten and nxt["leader"] in SILPH_LOCKED:            # Sabrina's door has a Rocket grunt on it until Silph Co. is cleared: the next OPEN gym, or Silph Co. first
            nxt = next((g for g in GYMS if g["leader"] not in beaten and g["leader"] not in SILPH_LOCKED), None)
            if nxt is None:
                return None, ("Sabrina's gym is next, but a Rocket grunt blocks its door until Silph Co. is cleared — quest('silph_co') first "
                              "(it trains the team on the building's Rocket trainers, then takes on your rival and Giovanni).")
        gym_map = next((m for m, leader in GYM_MAP_LEADER.items()
                        if leader == nxt["leader"]), None)
        if gym_map is None:
            return None, f"Don't know the map for {nxt['leader']}'s gym yet."
        return gym_map, f"{nxt['city']} Gym ({nxt['leader']})"

    # Below this lead-HP fraction, go_to stops travelling after a battle so the
    # model can heal() before walking into more wild grass (avoids a spiral to a
    # blackout, which would warp the player all the way back to a Pokémon Center).
    _TRAVEL_HP_FLOOR = 0.30

    # How a battle that interrupts travel is handled (see _go_to):
    #   "yield"     hand the encounter back to the model (the go_to tool): the call ends with a description of the
    #               battle, the model fights / catches / switches / flees, then calls go_to again to resume.
    #   "flee"      run from wild battles, auto-fight trainers (heal() and grind's relocation: plain transport).
    TRAVEL_MODES = ("yield", "flee")

    def _yield_encounter(self, target_name: str, trainer: bool, resume: str | None, call: str | None = None) -> str:
        """The go_to message for an encounter handed to the model: what appeared, whether it is worth a ball,
        the tools to answer it with, and the exact call that resumes the trip (`call` overrides go_to — a quest
        tool such as quest('ss_ticket') resumes itself)."""
        try:
            here = place_name(self.reader.read_current_map())
        except Exception:
            here = "this map"
        resume = self._dest_name(resume or target_name)
        self._trip = {"dest": resume, "target": target_name, "call": call}
        from agent import events
        events.emit("trip", f"{'trainer' if trainer else 'wild encounter'} on the way to {target_name} — handed to the model",
                    major=False)
        again = call or f"go_to({resume!r})"
        if self._in_safari_battle():
            try:
                foe = self.reader.read_enemy_lead()
                what = f"{foe.species_name} L{foe.level}" if foe and foe.species_id else "Pokémon"
            except Exception:
                what = "Pokémon"
            return (f"A SAFARI battle started at {here} on the way to {target_name}: a wild {what}. There are no moves here — "
                    f"use safari('ball' | 'bait' | 'rock' | 'run') (the observation says whether it is worth a ball), then call "
                    f"{again} to continue. Steps and Safari Balls are limited.")
        if trainer:
            return (f"A TRAINER battle started at {here} on the way to {target_name} (you can't flee it).{self._lead_note()} Win it with "
                    f"use_move / switch_pokemon / use_item, then call {again} to continue.")
        what, verdict = "Pokémon", ""
        try:
            foe = self.reader.read_enemy_lead()
            if foe and foe.species_id and not (foe.species_name or "").startswith("#"):
                what = f"{foe.species_name} L{foe.level} (HP {foe.current_hp}/{foe.max_hp})"
                if getattr(foe, "is_shiny", False):
                    what = "✨ SHINY " + what
                    verdict = (" CATCH IT: a shiny is 1 in 8192 — weaken it gently (never a strong move), sleep/paralyse it, then catch(); "
                               "never flee_battle or knock it out (load_state(9) retries).")
                balls = self._ball_count()
                party = self.reader.read_party()
                from game.constants import Addr as _Addr
                if self.mgba.read32(_Addr.BATTLE_TYPE_FLAGS) & _Addr.BATTLE_TYPE_GHOST:
                    return (f"A wild {what} appeared at {here} on the way to {target_name}. It is the Tower's ghost: it dodges every ball (can't be caught) — "
                            f"defeat it with use_move (or switch_pokemon), then call {again} to continue.")
                if balls > 0 and foe.species_id not in {p.species_id for p in party}:
                    from knowledge.catch_policy import evaluate
                    v = evaluate(party, foe.species_id, foe.level or 0,
                                 dex_owned=self.reader.read_dex_owned(foe.species_id),
                                 stored=self._stored_species())
                    verdict = (f" Worth a ball: {v.reason}." if v.catch else f" Not worth a ball: {v.reason}.") \
                        + f" ({balls} Poké Balls.)"
        except Exception:
            pass
        if self.nuzlocke:                                  # the run's rules outrank the catch policy's advice
            verdict = " " + self.nuzlocke.line(self.reader.read_party(), True) + "."
        return (f"A wild {what} appeared at {here} on the way to {target_name}.{verdict}{self._lead_note()} Fight it (use_move), "
                f"catch(), switch_pokemon or flee_battle(); then call {again} to continue.")

    def _handle_travel_battle(self, target_name: str, mode: str = "yield",
                              auto_trainers: bool = False, resume: str | None = None, call: str | None = None):
        """A battle interrupted travel. See TRAVEL_MODES. In "yield" mode every wild battle (and every trainer
        battle unless `auto_trainers`) ends the go_to call with a message for the model. Otherwise: trainer →
        auto-fight it (can't flee) so a trainer-dense dungeon is ONE go_to call, not dozens of LLM round-trips;
        wild → auto-flee and keep going (return None), unless the escape fails or HP is low.
        Returns a message to stop go_to, or None to continue travelling."""
        from game.constants import Addr
        from game.state import GameContext
        is_trainer = bool(self.mgba.read32(Addr.BATTLE_TYPE_FLAGS) & Addr.BATTLE_TYPE_TRAINER)
        if (mode == "yield" and not (is_trainer and auto_trainers)) or (is_trainer and self._in_grind):
            return self._yield_encounter(target_name, is_trainer, resume, call)
        if not is_trainer and (self._wild_shiny() or self._protected_wild()):          # never auto-flee or auto-fight a shiny (or a Nuzlocke's catchable encounter): the model catches it, whatever the trip's mode
            return self._yield_encounter(target_name, False, resume, call)
        low_hp_stop = mode != "flee"      # a heal trip is already on its way to the Center
        if is_trainer and mode == "flee" and call == "heal()" and self._has_must_need():
            # A trip to heal with a HURT party (only heal() passes call="heal()": the gym puzzles and grind's relocation also use "flee" and rely on the autopilot): auto-fighting the
            # trainer is how a watched run lost two Pokémon and then sat in the battle for 3.4 minutes of game time ("heal was stopped: no progress"). The model can switch to a
            # healthy mon or use a Potion; heal() resumes the trip.
            return (self._yield_encounter(target_name, True, resume, call)
                    + " Your party is hurt — switch to a healthy Pokémon or use a Potion rather than risk another faint.")
        if is_trainer:
            # Auto-fight the (usually weak) travel trainer with best-move logic. Hand
            # back to the model for anything that needs judgement — a loss, a fight that
            # didn't finish on autopilot (tough trainer / a forced switch after a faint),
            # or a scraped-through win that left the lead low. Trainers pay 1.5× XP, so when a teammate is
            # lagging it starts the fight and is tagged out for a finisher (see _train_fight).
            fought_at = self.reader.read_current_map()       # a blackout moves us to a Center: remember where the trainer stood
            lag = [(i, p) for i, p in self._lagging_mons() if can_battle(p) and p.max_hp
                   and p.current_hp / p.max_hp >= 0.7]
            if lag and not self._has_must_need():
                self._train_fight((lag[0][1].species_id, lag[0][1].max_hp))
            else:
                self._auto_fight()
            outcome = self.mgba.read8(Addr.BATTLE_OUTCOME)
            party = self.reader.read_party()
            if outcome in (Addr.B_OUTCOME_LOST, Addr.B_OUTCOME_DREW) or (
                    wiped_out(party)):
                # Remember WHERE we lost: a mandatory trainer on the way (the rival at Cerulean's north exit,
                # Route 22) beats an under-levelled team every time, and a retry loop of
                # lose → Pokémon Center → walk back → lose again helps nobody.
                here = fought_at
                losses = self._trainer_losses
                losses[here] = losses.get(here, 0) + 1
                if losses[here] >= 2:
                    return (f"Lost to a trainer near {place_name(here)} {losses[here]} times — you're "
                            f"not strong enough for the way to {target_name} yet. Do NOT retry: heal(), then "
                            "grind() to level up on a different route (or switch in a stronger Pokémon), and "
                            "come back.")
                return (f"Lost a trainer battle en route to {target_name} — heal (and "
                        f"revive any fainted mon), then go_to({target_name!r}) again.")
            if self._autopilot_unfinished():
                # Still fighting after a full auto pass — take over for the hard call.
                why = self._hand_back_reason() or (f"A tough trainer battle en route to {target_name} isn't resolving on autopilot.")
                return f"{why} Take over with use_move / switch_pokemon / use_item, then {call or f'go_to({target_name!r})'} again."
            if low_hp_stop and party and party[0].max_hp and party[0].hp_percent < self._TRAVEL_HP_FLOOR:
                return (f"Beat a trainer en route to {target_name}, but your lead's HP is "
                        f"low ({party[0].hp_percent:.0%}) — call heal(), then "
                        f"go_to({target_name!r}) again.")
            return None   # won cleanly — keep travelling
        flee = self._flee_battle()
        if flee.startswith(self.FLEE_FAINTED):                         # who comes out next is the model's choice, on a heal trip too
            if self.reader.detect_context() == GameContext.OVERWORLD:
                return f"A wild battle en route to {target_name} was lost. {flee} Then go_to({target_name!r}) again."
            return f"A wild battle started en route to {target_name}. {flee} When it is over, go_to({target_name!r}) again."
        if "Got away" not in flee and mode == "flee" and not self._in_grind:
            self._auto_fight()                     # a heal trip: no time to bother the model — win it and carry on
            if not self._autopilot_unfinished():
                return None
        if "Got away" not in flee:
            back = self._hand_back_reason()
            return ((f"{back} " if back else "") + f"A wild battle started en route to {target_name} and the escape "
                    f"failed — fight it with use_move, then go_to({target_name!r}) again.")
        party = self.reader.read_party()
        if low_hp_stop and party and party[0].max_hp and party[0].hp_percent < self._TRAVEL_HP_FLOOR:
            return (f"Fled a wild battle en route to {target_name}, but your lead's HP "
                    f"is low ({party[0].hp_percent:.0%}) — call heal(), then "
                    f"go_to({target_name!r}) again.")
        return None   # escaped; keep travelling

    VAR_SCENE_CINNABAR = 0x4071          # VAR_MAP_SCENE_CINNABAR_ISLAND: 1 = Blaine beaten, Bill is about to invite you to One Island

    def _bill_scene_pending(self) -> bool:
        """Blaine is beaten and we are on Cinnabar: stepping out starts Bill's scene, 'Come with me to One Island?' (YES/NO). A-mashing accepts it (the cursor starts on YES)
        and the Sevii detour (One -> Two -> Three Island, the Network Machine, Lostelle) begins — a long side story the Elite Four does not need, with a ferry the router
        knows nothing about. While the scene is pending the dialogue is advanced with B instead: B also turns the text over, and on the YES/NO box it is NO (Bill waits in
        the Pokémon Center). Probing for the box and then pressing A raced the text printing and still said yes."""
        try:
            return tuple(self.reader.read_current_map()) == (3, 8) and self.reader.read_var(self.VAR_SCENE_CINNABAR) == 1
        except Exception:
            log_once("advance.bill", "nav: reading the Cinnabar scene variable failed (ignored)")
            return False

    def _settle_after_warp(self, tries: int = 50) -> None:
        """A warp changes the map while the screen is still fading, and a door then walks the player out: wait, pressing nothing, until the field is back and the player has stopped.
        Returning mid-fade made the next call "not in the overworld": no flight (a shop() walked into Victory Road) and a refused fly_to."""
        from game.state import GameContext
        last, still = None, 0
        for _ in range(tries):
            self.mgba.tick(8)
            ctx = self.reader.detect_context()
            if ctx == GameContext.IN_BATTLE:
                return
            now = (tuple(self.reader.read_current_map()), tuple(self.reader.read_player_pos()))
            still = still + 1 if ctx == GameContext.OVERWORLD and now == last else 0
            last = now
            if still >= 2:
                return

    def _question_up(self) -> bool:
        """A script's Yes/No or multiple-choice box is waiting for an answer. Walking must never press into one: A answers it YES, and the B held for the Running Shoes
        answers it NO (Three Island's bikers: a walk said No, was pushed back a tile and walked up to them again, over a thousand presses in one shop() call)."""
        from game.constants import Addr
        from game.memory_reader import active_task_funcs
        from game.state import GameContext
        if self.reader.detect_context() != GameContext.IN_MENU:
            return False
        return bool(active_task_funcs(self.mgba) & Addr.SCRIPT_CHOICE_TASKS)

    def _question_message(self) -> str:
        return (f"A question came up on the way (at {self.reader.read_player_pos()}) and is waiting for your answer: answer_prompt('yes' / 'no') for a Yes/No box "
                "(for a list, D-pad + A). Then carry on where you were going.")

    def _advance_to_control(self, tries: int = 10, stop_at_question: bool = False):
        """Press A to advance a dialog / menu / trainer-engagement into either
        overworld control or a battle. Dungeons are full of trainers whose spotting
        scene locks the player (DIALOG_OPEN / TRANSITIONING); without
        this, walk_to/go_to can't act and the agent is pinned. Returns the context.
        `stop_at_question` (the travel tools) leaves a script's question unanswered for the model."""
        from game.state import GameContext
        for _ in range(tries):
            ctx = self.reader.detect_context()
            if ctx in (GameContext.OVERWORLD, GameContext.IN_BATTLE):
                return ctx
            from game.constants import Addr
            if self.mgba.read32(Addr.GMAIN_CALLBACK2) == Addr.NAMING_CB2:
                return ctx                             # the naming keyboard: every A types a letter (enter_name names it)
            sender = getattr(self, "_send_next_mon", None)
            if sender is not None:
                try:
                    if sender():               # forced replacement after a faint: B can't cancel it
                        continue
                except Exception:
                    log_once("advance.send_next_mon", "nav: _send_next_mon failed while advancing to control (ignored)")
            # A stray full-screen menu (Bag / party / summary / TM Case / map): A would USE or
            # SELECT things in it (that is how a left-open Bag drank potions in a loop) — back out.
            in_screen = self.mgba.read32(Addr.GMAIN_CALLBACK2) in Addr.FULLSCREEN_MENU_CB2
            bill = self._bill_scene_pending()                                # its question is always declined (B): see _answer_prompt
            if stop_at_question and not bill and self._question_up():
                return ctx
            back = in_screen or bill
            if ctx == GameContext.DIALOG_OPEN and step_off_sign(self.mgba, self.reader):
                continue                               # a sign the bike was rolled into: A reopens it for ever
            self.mgba.tap("B" if back else "A")
            self.mgba.tick(30 if in_screen else 10)    # menu inputs drop mid-fade: give B time
        return self.reader.detect_context()

    def _register_go_to_stall(self, target_name: str, end_map) -> str | None:
        """Track consecutive go_to calls that end at the SAME map without reaching the
        target. A genuinely-progressing journey ends somewhere new (or arrives) each
        call; ending at the same map repeatedly means the path is gated (an unbeaten
        local Gym, a story event, or a missing HM). Since the resumable "call go_to
        again" message otherwise loops the agent forever — the Pewter guard shuffling
        it back to the gym reads as movement, i.e. "progress" — after 3 stalls we
        return actionable guidance instead. Returns that guidance, or None to let the
        caller send its normal resume message."""
        key = (target_name, end_map)
        if key == self._go_to_last_end:
            self._go_to_stalls += 1
        else:
            self._go_to_last_end = key
            self._go_to_stalls = 1
        if self._go_to_stalls < 3:
            return None
        self._go_to_stalls = 0            # fresh 3-strike window after we've advised
        self._go_to_last_end = None
        here = place_name(end_map)
        from knowledge.map_graph import DUNGEON_MAPS
        from knowledge.vr_data import FLOORS as _VR_FLOORS
        if tuple(end_map) in _VR_FLOORS:
            return (f"You're inside {here}: its way on is a boulder puzzle that walk_to cannot solve (a boulder has to be pushed onto a floor switch to open the barrier). "
                    "go_to plans it for you in both directions — 'Indigo Plateau' (or quest('victory_road')) to go on, any town to the south to go back — and resumes after each battle.")
        if end_map in DUNGEON_MAPS:
            # A cave maze, not a gated road — don't send the "you need an HM" message that
            # made the agent backtrack out of Mt. Moon. Tell it to keep pushing through.
            return (f"You're still inside {here} — a cave maze, NOT a gated road (no HM "
                    f"needed). Keep pushing to the far-side exit: call go_to again toward "
                    f"your destination, use_move to beat any trainer blocking the path, and "
                    f"heal() only if HP is low. Don't backtrack out the way you came in.")
        from knowledge.leafgreen_data import GYMS
        beaten = set(self.ltm.data.get("gyms_beaten", []))
        nxt = next((g for g in GYMS if g["leader"] not in beaten), None)
        if nxt and (nxt["city"] in here or here in nxt["city"]):
            return (f"Blocked: you've circled back to {here} 3× trying to reach "
                    f"{target_name}. Kanto keeps a city's road onward shut until its "
                    f"Gym Leader is beaten, and you still owe {nxt['leader']} here. Stop "
                    f"retrying that route — challenge the gym: go_to('Gym'), then "
                    f"challenge_leader().")
        return (f"Blocked reaching {target_name}: you've ended at {here} 3× with no "
                f"progress, so the way on is gated — likely a story event to finish "
                f"here or an HM you don't have yet (Cut/Surf/Strength). Do something "
                f"else (explore {here}, review objectives, or heal) rather than "
                f"repeating this route.")

    def _gate_ok(self, req) -> bool:
        """Does the player currently meet a knowledge.gates.Req?"""
        from knowledge.gates import HM_BADGE
        try:
            if req.alt_flag is not None and self.reader.read_flag(req.alt_flag):
                return True
            if req.kind == "flag":
                return bool(self.reader.read_flag(int(req.value)))
            if req.kind == "flag_clear":
                return not self.reader.read_flag(int(req.value))
            if req.kind == "key_item":
                return int(req.value) in self.reader.read_key_items()
            if req.kind == "badges":
                return self.reader.read_badges()[0] >= int(req.value)
            if req.kind == "level":
                return max((p.level for p in self.reader.read_party()), default=0) >= int(req.value)
            if req.kind == "hm":
                move_id, bit = HM_BADGE[req.value]
                if req.value == "Fly" and self._party_knows(move_id) is False and not self._fly_learners():
                    return True                   # nobody in the party CAN learn Fly: an impossible gate would stall the trip for good
                return self._party_knows(move_id) and bool(self.reader.read_badges()[1] >> bit & 1)
        except Exception:
            log_once(f"gate.{req.kind}", "nav: could not check the %s requirement — treating it as met (ignored)", req.kind)
            return True                       # never block travel on a read hiccup
        return True

    def _gate_preview(self, target_map, pos=None) -> str | None:
        """Why a trip from here to `target_map` is gated right now (the same text go_to would answer with), or None when the road is open / unknown. Plans only: nothing walks."""
        try:
            from knowledge.map_graph import node_for, route_to
            cur = tuple(self.reader.read_current_map())
            px, py = self.reader.read_player_pos()
            cur_node = node_for(*cur, px, py)
            goal = node_for(*tuple(target_map)[:2], *pos) if pos else tuple(target_map)      # a tile, so a split map's region counts (Route 16's west end is behind a gate)
            route = route_to(cur_node, goal, avoid_maps=self._avoid_maps)
            if not route:
                return None
            return self._respect_gates(cur_node, goal, route, set())[1]
        except Exception:
            log_once("nav._gate_preview", "nav._gate_preview: tolerated failure (assuming the road is open)")
            return None

    def _respect_gates(self, cur_node, target_map, route, avoid):
        """If `route` enters a map whose story requirement isn't met (Silph Scope, Poké Flute, Tea, Surf,
        Strength, badges), look for a route that avoids it; else return (route, hint) so go_to explains
        what to get first instead of walking into a locked road. Returns (route, None) when fine."""
        from knowledge.gates import unmet_gates
        from knowledge.gates import SNORLAX_REQ
        from knowledge.map_graph import SNORLAX_LINKS, route_to
        blocked = set(avoid)
        banned_maps: set = set()
        first_hint = None
        for _ in range(6):
            unmet = unmet_gates(route, self._gate_ok)
            if not unmet:
                return route, None
            idx, req = unmet[0]
            first_hint = first_hint or req.hint          # explain the SHORTEST route's gate, not a detour's
            prev = cur_node if idx == 0 else route[idx - 1][2]
            blocked.add((prev, route[idx][0], route[idx][1]))
            # Ban the WHOLE gated map: a gated city has several doors (Saffron's four gatehouses, each
            # with two mat tiles) and blocking one edge at a time ran out of retries on the same gate.
            # (A crossing INSIDE a map — a Cut tree, a Snorlax, a stretch of water — bans only its own edge: banning the map the player is standing on cut every strict route off at the start,
            # and the region-blind fallback then planned straight through the other Snorlax.)
            if tuple(route[idx][2][:2]) != tuple(prev[:2]):
                banned_maps.add(tuple(route[idx][2][:2]))
            alt = None
            for _try in range(4):
                alt = route_to(cur_node, target_map, avoid_edges=blocked, avoid_maps=banned_maps, coarse=False)
                if alt:
                    break                       # the exact graph knows where the Snorlax lie: a plan of its past Route 16's Cut tree walks round the sleeper
                alt = route_to(cur_node, target_map, avoid_edges=blocked, avoid_maps=banned_maps)
                if not alt or any(st[0] == "snorlax" for st in alt):
                    break
                # The region-blind fallback cannot see a Snorlax in the road: a plan through Route 12 / 16 with the Snorlax still asleep would stall ("could not cross"). Ban those maps and look again.
                asleep = {tuple(st[2][:2]) for st in alt if tuple(st[2][:2]) in SNORLAX_LINKS and not self._gate_ok(SNORLAX_REQ[tuple(st[2][:2])])}
                if not asleep:
                    break
                banned_maps |= asleep
                alt = None
            if not alt:
                return route, first_hint
            route = alt
        return route, first_hint

    # Towns with their own Pokémon Center (Pallet has none). Healing at a town's Center the first time we
    # arrive also makes it the blackout respawn point, so a loss never sends us back across the map.
    _PC_TOWNS = PC_TOWNS            # knowledge.travel_rules

    def _maybe_visit_new_town(self, town, destination: str) -> None:
        """First arrival in a town with a Center: walk in and talk to Nurse Joy (heals HP+PP and sets the
        respawn point), then carry on. Skipped while already heading to a Center (no recursion)."""
        from game.state import GameContext
        town = tuple(town[:2])
        if town not in self._PC_TOWNS or "pokemon center" in str(destination).lower() \
                or self._in_town_visit:
            return
        seen = self.ltm.data.setdefault("pc_visited", [])
        key = f"{town[0]},{town[1]}"
        if key in seen:
            return
        if self.reader.detect_context() != GameContext.OVERWORLD:
            return
        self._in_town_visit = True
        try:
            from agent import events
            events.emit("trip", f"first visit to {place_name(town)}: healing at its Center to set the respawn point",
                        major=False)
            res = self._heal(force=True)
            if res.startswith(("Healed", "Party is already")):
                seen.append(key)             # only count it once we actually reached the nurse
                try:
                    self.ltm.save()
                except Exception:
                    pass
        finally:
            self._in_town_visit = False

    def _has_must_need(self) -> bool:
        return any(n.level == "must" for n in self._readiness())

    def _readiness(self):
        """knowledge.readiness needs for the current party/bag/money/gym progress ([] on any read hiccup)."""
        from knowledge.readiness import FLAG_POKEDEX, FLAG_SILPH_DONE, assess
        try:
            bag = self.reader.read_bag()
            balls = sum(bag.get(b, 0) for b in (1, 2, 3, 4))
            pots = sum(q for iid, q in self.reader.read_items_pocket() if iid in (13, 22, 21))
            try:
                tms = self.reader.read_tmhm_pocket()
            except Exception:
                tms = None
            party = self.reader.read_party()
            from knowledge.trainer_xp import hint
            xp = hint(max((p.level for p in party), default=0), int(self.ltm.data.get("badges_earned", 0)), self.reader.read_flag, self._has_bicycle()) if party else ""
            return assess(party, balls, pots, self.reader.read_money(),
                          self.ltm.data.get("gyms_beaten", []), tms=tms, pokedex=bool(self.reader.read_flag(FLAG_POKEDEX)), trainer_hint=xp,
                          silph_done=bool(self.reader.read_flag(FLAG_SILPH_DONE)), move_nudge=self._move_nudge(party))
        except Exception:
            return []

    def _go_to_tool(self, destination: str = "", force: bool = False, auto_trainers: bool = False) -> str:
        """The model-facing go_to: travel only. It will NOT start a trip while the party is hurt or out of
        attack PP (heal first — a blackout or a wasted wild-battle spiral costs far more than the detour),
        and it reminds the model of the other fundamentals (restock, catch, train, level for the gym) so the
        convenient travel tool doesn't quietly replace them. `force` overrides the pre-flight check.

        Encounters are handed back to the model (mode "yield"): a wild battle — or a trainer, unless
        `auto_trainers` — ends the call with a description; after answering it the model calls go_to again (with
        no destination it resumes the trip in progress)."""
        from game.state import GameContext
        from knowledge.readiness import blocking
        destination = (destination or "").strip()
        if not destination:
            trip = self._trip
            if not trip:
                return "No trip in progress — call go_to('<place>') with a destination."
            destination = trip["dest"]
        dest = str(destination).lower()
        exempt = any(k in dest for k in ("pokemon center", "poke center", "pokecenter", "mart"))
        needs = self._readiness()
        here = tuple(self.reader.read_current_map())
        if here in ((1, 40), (1, 41)) or (here == (1, 39) and any(n.code == "heal" for n in needs) and self._cave_can_wait()):
            # Victory Road's upper floors have no Center to reach, and heal() there only uses the Bag: a "heal first" gate would refuse every go_to forever (24 refusals in the latest runs,
            # the model's way out was force=true). The hurt party stays a warning; quest('victory_road') / the next floor's trip carry on. On 1F a scratched party (heal() itself stays in the
            # cave for it) is no refusal either.
            needs = [n for n in needs if n.code != "heal"]
        if (not force and not exempt and self.reader.detect_context() == GameContext.OVERWORLD
                and blocking(needs)):
            return ("Not travelling yet — sort this out first:\n" + "\n".join("⛔ " + n.text for n in blocking(needs))
                    + "\nThen go_to again (or pass force=true to go anyway).")
        self._repel_trip = True                 # only the model's own trips: hunts, grinds and quests travel through _go_to and want their encounters
        try:
            out = self._go_to(destination, mode="yield", auto_trainers=auto_trainers)
        finally:
            self._repel_trip = False
        notes = [n.text for n in self._readiness() if n.level == "should"][:3]
        if notes:
            out += "\n(Before the next leg: " + "; ".join(notes) + ")"
        return out

    @staticmethod
    def _gym_city(gym_map):
        """(bank, id) of the outdoor city a gym interior belongs to, or None."""
        from knowledge.leafgreen_data import GYMS, GYM_MAP_LEADER
        leader = GYM_MAP_LEADER.get(tuple(gym_map[:2]))
        if not leader:
            return None
        city_name = next((g["city"] for g in GYMS if g["leader"] == leader), None)
        return next((k for k, v in MAP_NAMES.items() if v == city_name and k[0] == 3), None)

    _HOP_BUDGET = 40              # hops one go_to call may take before it reports "budget"
    MAX_TRIP_DEPTH = 4            # go_to -> gym city -> first-visit heal -> go_to(Pokemon Center) is 3 deep; more is a loop

    @staticmethod
    def _battle_stop_reason(msg: str) -> str:
        """Why _handle_travel_battle ended a trip, from its message (pinned by tests so the wording can't drift)."""
        if "escape failed" in msg or msg.startswith("A tough trainer"):
            return "battle_unresolved"
        if msg.startswith(("Lost a trainer", "Lost to a trainer")):
            return "lost"
        if "HP is low" in msg:
            return "low_hp"
        return "battle"                       # a wild Pokémon / trainer handed to the model

    def _scene_stop(self, stop_at_maps) -> str:
        """'' normally; when the player stands in one of `stop_at_maps`, the (recorded) message that ends the trip there."""
        if not stop_at_maps:
            return ""
        here = tuple(self.reader.read_current_map())
        if here in {tuple(m) for m in stop_at_maps}:
            return self._stop("scene", f"A scripted scene took you to {place_name(here)} — the trip ends there.")
        return ""

    def _stop(self, reason: str, msg: str) -> str:
        """Record WHY the current trip ended (arrived / battle / lost / low_hp / no_route / gated / no_walk / stall /
        blocked / budget / nested / scene / question / unknown_destination) and return the message unchanged."""
        self._stop_reason = reason
        return msg

    def _go_to(self, destination: str, mode: str = "yield", auto_trainers: bool = False,
               resume_call: str | None = None, stop_at_maps: tuple = ()) -> str:
        """Travel (see _go_to_inner) with a depth guard and a recorded, structured stop reason: `last_trip_stop`
        = {reason, target, map} and one `trip` event per outermost trip — so "Stopped at X en route…" from a spent
        hop budget no longer looks the same as an interrupted trip."""
        depth = self._go_depth
        resume_call = resume_call or self._tool_call or None                       # shop / pc / daycare …: "call go_to('map:12,7')" lost what the trip was for
        shown = self._dest_name(destination)
        if depth >= self.MAX_TRIP_DEPTH:
            return self._stop("nested", f"Travel to {shown!r} is nested {depth} deep (a heal or a first-visit "
                                        "stop led back into travel) — stopping so it can't loop. Call it again from here.")
        self._go_depth = depth + 1
        self._stop_reason = None
        try:
            escaped = flew = repelled = ""
            out = self._cross_water(destination, mode, auto_trainers, resume_call)
            if out is None:
                escaped = self._escape_ahead(destination)
                flew = self._fly_ahead(destination)
                # The model's own trips and heal trips only: hunts, grinds and quests travel through here too and want their encounters. A heal trip flees them all, so a Repel costs it nothing.
                if depth == 0 and (self._repel_trip or (resume_call == "heal()" and not self._grind_run)):
                    repelled = self._repel_ahead(destination, spare_uncaught=self._repel_trip)
                out = self._go_to_inner(destination, mode, auto_trainers, resume_call, stop_at_maps)
            if escaped:
                out = f"{out} {escaped}"
            if flew:
                out = f"{out} {flew}"
            if repelled:
                out = f"{out} {repelled}"
        finally:
            self._go_depth = depth
        reason = self._stop_reason or ("arrived" if str(out).startswith("Arrived") else "stopped")
        try:
            here = self.reader.read_current_map()
        except Exception:
            here = None
        self.last_trip_stop = {"reason": reason, "target": destination, "map": here}
        if depth == 0 and reason != "arrived":
            from agent import events
            events.emit("trip", f"trip to {shown} ended: {reason}", major=False, reason=reason, target=shown)
        return out

    def _repel_ahead(self, destination: str, spare_uncaught: bool = True) -> str:
        """Use a Repel before a long walk through routes the team has outgrown (knowledge.repel.travel_item): the note to append to the trip's result, "" when none was used. Runs after
        any flight, so it is judged on the walk that is left. Never blocks a trip."""
        from game.state import GameContext
        from knowledge.distance import route_tiles
        from knowledge.map_graph import node_for, route_to
        from knowledge.repel import VAR_REPEL_STEP_COUNT, travel_item
        from knowledge.shopping import ITEM_NAMES
        try:
            if self.nuzlocke or self.reader.detect_context() != GameContext.OVERWORLD:
                return ""
            target, _name = self._resolve_destination(destination)
            if target is None:
                return ""
            cur = tuple(self.reader.read_current_map())
            start = node_for(*cur, *self.reader.read_player_pos())
            route = route_to(start, tuple(target), avoid_maps=self._avoid_maps)
            if not route:
                return ""
            party = self.reader.read_party()
            lead = next((p for p in party if can_battle(p)), None)
            if lead is None:
                return ""
            uncaught = (lambda sid: self.reader.read_dex_owned(sid) is False) if spare_uncaught and self._completion_run() else None
            iid = travel_item([cur] + [dest for _kind, _arg, dest in route], route_tiles(route, start), lead.level,
                              self.reader.read_var(VAR_REPEL_STEP_COUNT), self.reader.read_bag(), len(party), uncaught)
            if iid is None or not self._field_use_item(ITEM_NAMES[iid]).startswith("Used"):
                return ""
            return f"(Used a {ITEM_NAMES[iid]} for the walk: wild Pokémon below L{lead.level} stay away. grind() and hunts walk it off before they start.)"
        except Exception:
            log_once("nav._repel_ahead", "nav._repel_ahead: tolerated failure (walking without a Repel)")
            return ""

    _FLY_LEAVE_MAX = 60          # tiles of walking to open air (a Pokémon Center's door) that still leave a flight worth taking

    def _fly_ahead(self, destination: str) -> str:
        """Fly toward `destination` first when that beats walking there: the note to append to the trip's result ("" when it walks). A watched run with Fly on the team walked from the
        Plateau to Route 15 through Victory Road, Viridian Forest and Mt. Moon — every wild battle on the way a model decision — and never called fly_to. The model names places, not routes,
        so the travel code takes the cheaper one: from open air it flies to the visited town nearest the destination (knowledge.flight); from inside a building it walks out first. Never
        blocks a trip — any failure walks as before."""
        if self._flying_ahead:
            return ""
        try:
            self._flying_ahead = True
            return self._fly_ahead_inner(destination)
        except Exception:
            log_once("nav._fly_ahead", "nav._fly_ahead: tolerated failure (walking instead)")
            return ""
        finally:
            self._flying_ahead = False

    def _fly_towns(self) -> dict:
        """{town map: Fly name} of the towns the party can fly to right now ({} without a Pokémon that knows Fly and the Thunder Badge, or before any town was visited)."""
        from agent.skills.hm import FLY_SPOTS
        from knowledge.team import hm_status
        try:
            if not self.reader.read_badges()[1] >> 2 & 1 or not hm_status(self.reader.read_party(), "Fly")[0]:
                return {}
            return {spot[0]: key for key, spot in FLY_SPOTS.items() if self.reader.read_flag(spot[2])}
        except Exception:
            log_once("nav._fly_towns", "nav._fly_towns: tolerated failure (no flying)")
            return {}

    def _fly_ahead_inner(self, destination: str) -> str:
        from game.state import GameContext
        from knowledge.distance import route_tiles
        from knowledge.escape import can_teleport
        from knowledge.flight import best_flight, cave_toll
        from knowledge.ferry import side_of
        from knowledge.map_graph import node_for, route_to
        if self.reader.detect_context() == GameContext.TRANSITIONING:
            self._settle_after_warp()                    # just through a door (a press_button can leave one half done)
        if self.reader.detect_context() != GameContext.OVERWORLD:
            return ""
        towns = self._fly_towns()
        if not towns:
            return ""
        target, _name = self._resolve_destination(destination)
        cur = tuple(self.reader.read_current_map())
        if target is None or cur in self._fly_failed or side_of(cur):          # the islands' fly map has no Kanto towns
            return ""
        px, py = self.reader.read_player_pos()
        start = node_for(*cur, px, py)
        goal = tuple(target) if len(target) == 3 else None
        target = tuple(target[:2])
        if cur == target and (goal is None or start == goal):
            return ""
        route = route_to(start, goal or target, avoid_maps=self._avoid_maps)
        if no_walk_reason(cur, target, (px, py)):
            walk, route = None, None                         # no walking route at all: any flight is the way (the advice used to say "fly there if you can")
        else:
            walk = route_tiles(route, start) + cave_toll(route, cur) if route else None
        leave, out_map, out_node = 0.0, None, None
        if not can_teleport(cur):                            # indoors: Fly works only outdoors — walk out first when the door is near
            if not route:
                return ""
            for i, (_kind, _arg, dest) in enumerate(route):
                if can_teleport(tuple(dest[:2])):
                    leave, out_map, out_node = route_tiles(route[:i + 1], start) + cave_toll(route[:i + 1], cur), tuple(dest[:2]), tuple(dest)
                    break
            if out_map is None or leave > self._FLY_LEAVE_MAX:
                return ""

        pick = best_flight(walk, target, towns, leave=leave, here=out_map or cur, rest=self._walk_from_town(target, goal, leaving=cur))
        if pick is None:
            return ""
        town, saved = pick
        name = place_name(town)
        if out_map is not None:
            # Out of the building, onto the street — the same PART of it the route leaves by: "Route 23" alone is its north half as much as its south, and walking out to it from Victory Road
            # went south through the reverse puzzle on the way north.
            self._go_to(f"map:{out_map[0]},{out_map[1]},{out_node[2]}" if len(out_node) == 3 else place_name(out_map), mode="flee")
            if tuple(self.reader.read_current_map()) != out_map:
                return ""
        res = self._fly_to(towns[town])
        if not res.startswith("Flew"):
            self._fly_failed.add(tuple(self.reader.read_current_map()))
            return ""
        how = "no walking route" if saved == float("inf") else f"saves about {int(saved)} tiles of walking and its wild battles"
        return f"(Flew to {name} on the way — {how}.)"

    def _walk_from_town(self, target: tuple, goal, leaving: tuple | None = None):
        """rest(town) for the flight choice: the walking tiles left after landing in `town` (None = no way on) — by each town's real route to the goal, from the tile the flight lands on ("the town" as
        a whole borrows ways out its landing has not got), with the half of a split map (Route 20's east sea is reached from Fuchsia, not Cinnabar) and the Victory Road toll. `leaving` is where the trip
        is now: from inside Victory Road, a town from which the way climbs through the cave again is no way at all (see _redoes_the_cave)."""
        from knowledge.distance import route_tiles
        from knowledge.flight import cave_toll
        from knowledge.fly_spots import FLY_LANDINGS
        from knowledge.map_graph import node_for, route_to

        def rest(town):
            if goal is None and tuple(town[:2]) == target:
                return 0.0
            landed = node_for(*town, *FLY_LANDINGS[tuple(town[:2])])
            way = route_to(landed, goal or target, avoid_maps=self._avoid_maps)
            if way is None or self._redoes_the_cave(leaving, way):
                return None
            return route_tiles(way, landed) + cave_toll(way)
        return rest

    def _redoes_the_cave(self, leaving: tuple | None, way) -> bool:
        """Is `leaving` inside Victory Road and `way` (a route from outside it) a climb through its floors again? Leaving resets the cave's boulder puzzles, which no count of floor warps shows:
        from 2F with its switches pressed, "Dig out and start over from the south door" was priced under walking on."""
        from knowledge.flight import cave_toll
        from knowledge.map_graph import VICTORY_ROAD_MAPS
        return bool(leaving) and tuple(leaving) in VICTORY_ROAD_MAPS and cave_toll(way) > 0

    _WARP_OUT_TILES = 20          # opening the Bag or the party menu and the warp itself, as tiles of walking
    _ROPE_MIN_SAVING = 80         # a rope costs ¥550: only for a real walk. Dig and Teleport are free and need only beat the walk by knowledge.flight.MIN_SAVING

    def _escape_ahead(self, destination: str) -> str:
        """Leave by Escape Rope / Dig (from a cave) or Teleport (from open air) first when that beats walking to `destination`: the note to append to the trip's result ("" when it walks). The
        game itself says where each lands (SaveBlock1's escape and last-heal warps), so the walk from there — on foot or by a flight — is compared with the walk from here. A watched run
        walked out of Victory Road floor by floor with an Escape Rope in the Bag. Never blocks a trip."""
        if self._flying_ahead:
            return ""
        try:
            return self._escape_ahead_inner(destination)
        except Exception:
            log_once("nav._escape_ahead", "nav._escape_ahead: tolerated failure (walking instead)")
            return ""

    def _warp_out_options(self, cur: tuple):
        """(how, move id or None, saved warp) of each way to warp out of `cur`, cheapest first; `how` is what is shown."""
        from game.constants import Addr
        from knowledge.escape import DIG_ID, ROPE_ID, TELEPORT_ID, can_escape, can_teleport
        known = {m for p in self.reader.read_party() for m in (p.move_ids or [])}
        if can_escape(cur):
            if DIG_ID in known:
                yield "Dig", DIG_ID, self.reader.read_warp_slot(Addr.ESCAPE_WARP_OFFSET)
            elif self.reader.read_bag().get(ROPE_ID):
                yield "Escape Rope", None, self.reader.read_warp_slot(Addr.ESCAPE_WARP_OFFSET)
        elif can_teleport(cur) and TELEPORT_ID in known:
            yield "Teleport", TELEPORT_ID, self.reader.read_warp_slot(Addr.LAST_HEAL_WARP_OFFSET)

    def _escape_ahead_inner(self, destination: str) -> str:
        from game.state import GameContext
        from knowledge.distance import route_tiles
        from knowledge.ferry import side_of
        from knowledge.flight import MIN_SAVING, cave_toll, cheapest_flight
        from knowledge.map_graph import MAP_KIND, nearest_of_kind, node_for, route_to
        if self.reader.detect_context() == GameContext.TRANSITIONING:
            self._settle_after_warp()
        if self.reader.detect_context() != GameContext.OVERWORLD:
            return ""
        cur = tuple(self.reader.read_current_map())
        if cur in self._escape_failed or side_of(cur):
            return ""
        option = next(iter(self._warp_out_options(cur)), None)
        if option is None or option[2] is None:
            return ""
        how, _move, (exit_map, exit_pos) = option
        exit_map = tuple(exit_map)
        if exit_map == cur:
            return ""
        target, _name = self._resolve_destination(destination)
        if target is None:
            return ""
        goal = tuple(target) if len(target) == 3 else None
        target = tuple(target[:2])
        if cur == target:
            return ""
        px, py = self.reader.read_player_pos()
        route = route_to(node_for(*cur, px, py), goal or target, avoid_maps=self._avoid_maps)
        if not route or no_walk_reason(cur, target, (px, py)):
            return ""
        walk = route_tiles(route, node_for(*cur, px, py)) + cave_toll(route, cur)

        landing = node_for(*exit_map, *exit_pos)
        if "center" in destination.lower().replace("é", "e") and not destination.startswith("map:"):          # "the nearest Center" is judged from where the warp lands, not from here
            found = nearest_of_kind(landing, self._healer_kinds())
            if not found or MAP_KIND.get(found[0]) not in self._healer_kinds():
                return ""
            target, goal = tuple(found[0]), None
        onward = route_to(landing, goal or target, avoid_maps=self._avoid_maps)
        costs = [route_tiles(onward, landing) + cave_toll(onward)] if onward is not None and not self._redoes_the_cave(cur, onward) else []
        towns = self._fly_towns()
        flight = cheapest_flight(target, towns, here=exit_map, rest=self._walk_from_town(target, goal, leaving=cur)) if towns else None
        if flight:
            costs.append(flight[0])
        if not costs:
            return ""
        saved = walk - (self._WARP_OUT_TILES + min(costs))
        if saved < (self._ROPE_MIN_SAVING if how == "Escape Rope" else MIN_SAVING):
            return ""
        res = self._warp_out(how)
        if tuple(self.reader.read_current_map()) == cur:
            self._escape_failed.add(cur)
            return ""
        return f"({res} That saves about {int(saved)} tiles of walking and its wild battles.)"

    def _warp_out(self, how: str) -> str:
        """Use Dig / Teleport / an Escape Rope: the driver's own message."""
        return self._field_use_item("Escape Rope") if how == "Escape Rope" else self._use_hm(how)

    def _go_to_inner(self, destination: str, mode: str = "yield", auto_trainers: bool = False,
                     resume_call: str | None = None, stop_at_maps: tuple = ()) -> str:
        """Travel to a named map ("Pewter City", "Route 1") or waypoint ("Pokemon
        Center", "Mart", "Gym"), auto-routing across map connections AND building/
        cave warps. Re-routes from the current map after each hop.

        `mode` says what happens when a battle interrupts the trip (see TRAVEL_MODES): "yield" (default) ends the
        call so the model plays the encounter and resumes; "flee" runs from wild battles (heal trips);
        `resume_call` names the tool that resumes the trip (a quest tool; default go_to). A trip also stops —
        resumably — when the lead's HP drops low after an auto-fought battle, or if a hop is blocked (e.g. a cave splits the map so the far edge isn't
        walkable).

        `stop_at_maps`: maps at which the trip ENDS as soon as the player stands in one — for a caller whose trip is a trigger for a scripted scene that carries the player somewhere (quest('new_game')
        walks north out of Pallet Town so that Oak stops the player and pulls them into his lab): without it the trip re-planned from the lab and tried to leave through the door Oak's script blocks,
        13 attempts of about nine presses each."""
        from game.state import GameContext
        from knowledge.map_graph import route_to, node_for
        target_map, target_name = self._resolve_destination(destination)
        if target_map is None:
            return self._stop("unknown_destination", target_name)   # error message
        goal_node = None
        if len(target_map) == 3:                                    # a region of a split map: plan to the region, but everything map-level (gates, gyms, no-walk rules) uses the map
            goal_node, target_map = tuple(target_map), tuple(target_map[:2])

        # The Elite Four's rooms seal behind you: no trip anywhere leaves them (a watched run tried go_to('Pokemon Center') / shop() in Lorelei's room for 300 calls).
        from knowledge.league_rooms import LEAGUE_ROOM_MAPS, SEALED
        if tuple(self.reader.read_current_map()) in LEAGUE_ROOM_MAPS and tuple(target_map) not in LEAGUE_ROOM_MAPS:
            return self._stop("no_walk", f"Can't travel to {target_name} from here. {SEALED}")

        # Some trips have NO walking route (knowledge.travel_rules.NO_WALK, e.g. Cerulean back west of Route 4).
        why_not = no_walk_reason(self.reader.read_current_map(), target_map, self.reader.read_player_pos())
        if why_not:
            return self._stop("no_walk", f"There is no walking route to {target_name} from here: {why_not}. "
                                         f"{self._no_walk_advice(target_name)}")

        # A gym interior is often sealed from the planner's static view (Cut-tree doors: Vermilion,
        # Celadon, ...), which made it fall back to a region-blind route that marched into walls. Get to
        # the gym's CITY first (plain routing), then take the last hop from inside the city, where a
        # blocking tree is handled by the auto-Cut in the stall branch below.
        gym_city = self._gym_city(target_map)
        here = self.reader.read_current_map()
        if gym_city and here not in (gym_city, target_map):
            out = self._go_to(MAP_NAMES[gym_city], mode=mode, auto_trainers=auto_trainers, resume_call=resume_call)
            if not out.startswith("Arrived"):
                return out                       # the nested trip already recorded its reason

        cleared = False
        missed: set = set()                     # (from, to) crossings of this trip that landed in the wrong part of a split map
        for _hop in range(self._HOP_BUDGET):   # higher budget: auto-fled battles each cost a hop
            # A trainer spotting us, post-battle text, or a stray menu leaves the
            # game non-walkable. Advance it to overworld
            # or a battle before trying to route — otherwise we're pinned in a maze.
            ctx = self.reader.detect_context()
            if ctx not in (GameContext.OVERWORLD, GameContext.IN_BATTLE):
                ctx = self._advance_to_control(stop_at_question=True)
            if self._question_up():
                return self._stop("question", self._question_message())
            if ctx == GameContext.IN_BATTLE:
                stop = self._handle_travel_battle(target_name, mode, auto_trainers, destination, resume_call)
                if stop:
                    return self._stop(self._battle_stop_reason(stop), stop)
                continue   # fled; resume travelling
            if (msg := self._scene_stop(stop_at_maps)):
                return msg

            cur = self.reader.read_current_map()
            from knowledge.mansion_data import FLOORS as _MANSION
            if tuple(cur) in _MANSION and tuple(target_map) not in _MANSION and self._mansion_leave():
                continue                        # the Mansion's barriers hang on one statue switch: its own search gets us out
            from knowledge.vr_data import FLOORS as _VR_FLOORS
            if tuple(cur) in _VR_FLOORS and tuple(target_map) not in _VR_FLOORS:
                # Inside Victory Road the way on is the boulder puzzle, which the warp graph knows nothing about: a watched run's go_to / walk_to wandered 2F <-> 3F for 300 calls without
                # pushing the boulder onto 2F's second switch (and, from the Plateau, walked into the walled-in ladder pocket at (36,17)). The cave's own planner goes either way.
                resume = resume_call or f"go_to({self._dest_name(destination)!r})"
                if tuple(target_map) == (3, 9):
                    return self._get_victory_road(auto_trainers, call=resume, mode=mode)
                from knowledge.map_graph import node_for as _node_for, route_to as _route_to
                px, py = self.reader.read_player_pos()
                way = _route_to(_node_for(*cur, px, py), goal_node or target_map, avoid_maps=self._avoid_maps) or []          # the REGION asked for: "Route 23" alone routed south when its north half was meant
                if any(tuple(step[2])[:3] == (3, 42, "0") for step in way):         # the route leaves by the NORTH exit (a trip to the Plateau's Center, say): the puzzle forward, then on
                    msg = self._get_victory_road(auto_trainers, call=resume, mode=mode, to_route23=goal_node == (3, 42, "0"))
                    if not self._plateau_side():
                        return msg
                    continue
                if any(tuple(step[2])[:3] == (3, 42, "1") for step in way):         # the route leaves by the cave's SOUTH door (Route 23's south half): back south, the puzzle in reverse
                    if (msg := self._vr_back(resume, auto_trainers, mode=mode)):
                        return msg
                    self._fly_ahead(destination)                                    # out in the open: the rest may be a flight
                    continue
            lift = self._hideout_lift(tuple(target_map), resume_call or f"go_to({self._dest_name(destination)!r})")
            if isinstance(lift, str):
                return self._stop("blocked", lift)
            if lift:
                continue                        # the Rocket Hideout's lift goes where its panel says: the warp graph cannot know
            if tuple(cur) in _MANSION and tuple(target_map) in _MANSION and tuple(cur) != tuple(target_map) and self._mansion_to_floor(target_map):
                continue                        # floor to floor INSIDE the Mansion: its planner, not the warp graph (which sent a trip on 2F back down to 1F after every fight)
            if cur == target_map and (goal_node is None or node_for(*cur, *self.reader.read_player_pos()) == goal_node):
                self._go_to_stalls = 0          # reached it — clear any stall streak
                self._go_to_last_end = None
                self._trip = None
                from agent import events
                events.emit("trip", f"arrived at {target_name}", major=False)
                return self._stop("arrived", f"Arrived at {target_name}.")
            # Region-qualify the current node (Route 2's north/south halves route
            # differently) so a split map is crossed via its gate, not a sealed edge.
            px, py = self.reader.read_player_pos()
            cur_node = node_for(*cur, px, py)
            fails = self._edge_fail
            avoid = {k for k, n in fails.items() if n >= 2}
            route = route_to(cur_node, goal_node or target_map, avoid_edges=avoid, avoid_maps=self._avoid_maps)
            if not route and avoid:
                if cleared:            # already forgotten once in this call and the same dead edges came back: say so instead of looping on them
                    dead = ", ".join(f"{k[1]} {k[2]}" for k, n in fails.items() if n >= 2)[:120]
                    return self._stop("no_route", f"Every way to {target_name} from {place_name(cur)} is blocked right now (dead: {dead or 'learned this trip'}) — "
                                                  "something has to change first (a Pokémon that can Surf / Cut, a cleared path, or a heal).")
                cleared = True
                fails.clear()          # every known path is blocked — forget and retry fresh
                route = route_to(cur_node, goal_node or target_map, avoid_maps=self._avoid_maps)
            if not route:
                return self._stop("no_route", f"No route to {target_name} from {place_name(cur)} "
                                              f"(it may be behind a locked/blocked area).")
            route, why = self._respect_gates(cur_node, goal_node or target_map, route, avoid)
            if why:
                return self._stop("gated", f"Can't get to {target_name} yet: {why}")
            kind_step, arg, next_map = route[0]
            before = cur
            before_pos = (px, py)
            if kind_step == "connection":
                # Crossing at the nearest tile can land in another part of the far map than the plan needs; once it has, cross where the edge lands in that part.
                res = self._go_to_map(arg, dest=next_map[:2], **({"region": next_map[2]} if (cur_node, next_map) in missed else {}))
                now = tuple(self.reader.read_current_map())
                if len(next_map) == 3 and now == tuple(next_map[:2]) and node_for(*now, *self.reader.read_player_pos()) != next_map:
                    missed.add((cur_node, next_map))
            elif kind_step in ("cut", "surf", "snorlax"):   # a Cut tree / rock, or a stretch of water, between two regions of this map: walk to the tile beyond it (walk_to cuts / surfs on the way)
                res = self._walk_to(*arg)
            else:   # warp: walk onto the door/stairs tile (walk_to steps through)
                res = self._walk_to(*self._warp_exit_tile(arg))

            if self._question_up():                 # before the warp probes below press directions into it
                return self._stop("question", self._question_message())

            if kind_step == "warp" and self.reader.read_current_map() == before:
                self._press_on_warp(self._warp_exit_tile(arg))

            if (kind_step == "connection" and self.reader.read_current_map() == before and self.reader.detect_context() == GameContext.OVERWORLD
                    and ("no walkable path to any of its tiles" in str(res) or "No walkable opening" in str(res))):
                # The map says outright that this edge cannot be reached from here (a phantom edge on a split map — Route 23's north half is only reachable through the cave). Walking
                # toward it counted as "progress" and the dead edge was retried for 30 calls; mark it dead now and plan around it.
                fails[(cur_node, kind_step, arg)] = fails.get((cur_node, kind_step, arg), 0) + 2
                continue

            # Handle a battle that interrupted this hop.
            if self.reader.detect_context() == GameContext.IN_BATTLE:
                stop = self._handle_travel_battle(target_name, mode, auto_trainers, destination, resume_call)
                if stop:
                    return self._stop(self._battle_stop_reason(stop), stop)
                continue   # escaped; resume travelling
            if self.reader.detect_context() == GameContext.DIALOG_OPEN:
                continue   # a scene started on this hop (Bill at Cinnabar): not a blocked way, the loop top plays it

            after = self.reader.read_current_map()
            if after != before:
                fails.pop((cur_node, kind_step, arg), None)   # this edge works (again)
                self._maybe_visit_new_town(after, destination)
            if after == before:
                # Map didn't change — but in a big maze/dungeon one walk_to hop only
                # gets PART of the way to the exit warp. If the player still moved,
                # that's progress: re-route and keep going. Only give up when we're
                # truly pinned (same map AND didn't move at all this hop).
                if self.reader.read_player_pos() != before_pos:
                    continue
                # A Cut tree in the way (Vermilion Gym's door): if we can Cut, do it and carry on.
                if self._can_use_cut() and self._use_hm("cut").startswith("Used Cut"):
                    continue
                # A warp tile we're standing next to but that didn't fire: staircases can be DIRECTIONAL
                # (the Underground Path entrance only takes you when you step onto it from one side).
                # Try each approach direction once before declaring the edge dead.
                if kind_step == "warp" and self._probe_warp(self._warp_exit_tile(arg)):
                    continue
                if self.reader.detect_context() == GameContext.IN_BATTLE:
                    continue                  # a battle interrupted the probe: not a dead edge — the loop top handles it
                # Learn the dead edge: after two failures of the SAME hop (a puzzle door, an
                # HM obstacle, a switch we haven't hit) route_to avoids it and picks another
                # ladder/exit — so one new puzzle doesn't need a hand-made routing fix.
                edge = (cur_node, kind_step, arg)
                fails[edge] = fails.get(edge, 0) + 1
                guidance = self._register_go_to_stall(target_name, before)
                if guidance:
                    return self._stop("stall", guidance)
                here = place_name(before)
                if kind_step in ("warp", "cut", "surf"):                        # `arg` is the tile the walk was after: say what is in the way of it
                    res = self._with_reason(res, tuple(arg))
                return self._stop("blocked", f"Heading to {target_name}: stuck at {here} ({res}). "
                                             f"It may need something first (a cave/HM), or try again.")
        end_map = self.reader.read_current_map()
        guidance = self._register_go_to_stall(target_name, end_map)
        if guidance:
            return self._stop("stall", guidance)
        here = place_name(end_map)
        return self._stop("budget", f"Stopped at {here} en route to {target_name} after the {self._HOP_BUDGET}-hop "
                                    "budget (still travelling — call go_to again).")

    def _can_use_cut(self) -> bool:
        try:
            return self._knows_cut() and bool(self.reader.read_badges()[1] >> 1 & 1)
        except Exception:
            return False

    def _in_battle_now(self) -> bool:
        from game.state import GameContext
        return self.reader.detect_context() == GameContext.IN_BATTLE

    def _no_walk_advice(self, target_name: str) -> str:
        """What to do instead of walking: Fly if someone can, else the honest options."""
        try:
            from knowledge.team import hm_status
            party = self.reader.read_party()
            knower, capable = hm_status(party, "Fly")
            have_badge = bool(self.reader.read_badges()[1] >> 2 & 1)         # Thunder Badge
        except Exception:
            return "Fly there if you can, or load an earlier save."
        try:
            got_hm02 = bool(self.reader.read_flag(0x238))                     # FLAG_GOT_HM02
        except Exception:
            got_hm02 = True                                                   # unreadable: fall back to the teach / catch advice below
        if knower and have_badge:
            return f"{knower} knows Fly: fly_to the nearest visited town instead."
        if knower:
            return f"{knower} knows Fly but you need the Thunder Badge to use it outside battle."
        if not got_hm02:                                                 # the first thing to get is the HM itself
            return ("Nobody knows Fly — HM02 Fly is a free gift in the Route 16 house just west of Celadon: quest('fly'), then teach_move('Fly'). "
                    "Plan trips so you don't need to go back on foot until then.")
        if capable:
            return (f"Nobody knows Fly yet ({', '.join(capable)} could learn it) — teach it, or load an earlier save. "
                    "Plan trips so you don't need to go back west on foot.")
        return ("Nobody on the team can learn Fly — load an earlier save, or find a Pokémon that can learn it "
                "(inspect_pokemon / pc('list', detail=true) show who can) before you head east again.")

    def _press_on_warp(self, tile: tuple[int, int]) -> bool:
        """Standing on a staircase / arrow-mat tile the walk just stepped onto: press the direction that fires it (East / West for the directional stairs — the Celadon Dept.
        Store's — or the arrow's own). Stepping off and on again never fires them, and used to loop D / U on the stairs 20 times before a probe found the side. True if the map changed."""
        if tuple(self.reader.read_player_pos()) != tuple(tile):
            return False
        try:
            press = self.tilemap.warp_press(*tile)
        except Exception:
            return False
        if not press:
            return False
        before = self.reader.read_current_map()
        self.mgba.hold(press, 20)
        self.mgba.tick(72)
        return self.reader.read_current_map() != before

    def _probe_warp(self, warp: tuple[int, int], _seen=None) -> bool:
        """Step onto `warp` from each side (Up/Left/Right/Down into it) until the map changes. True if
        it did. Verified live: the Underground Path (Route 5) stairs at (7,4) only fire from one side."""
        before = self.reader.read_current_map()
        wx, wy = warp
        # Already standing ON an exit mat (arrive-on-the-mat, e.g. after a gym fight): arrow warps fire
        # when you press the arrow's direction while standing on them, so try that first.
        if self.reader.read_player_pos() == (wx, wy):
            if self._press_on_warp((wx, wy)):                   # a staircase / arrow mat: its own direction first
                return True
            for btn in ("Down", "Left", "Right", "Up"):
                self.mgba.hold(btn, 20)
                self.mgba.tick(72)
                if self.reader.read_current_map() != before:
                    return True
                if self.reader.read_player_pos() != (wx, wy):
                    break                               # walked off the mat; fall through to approaches
        for dx, dy, btn in ((0, 1, "Up"), (1, 0, "Left"), (-1, 0, "Right"), (0, -1, "Down")):
            stand = (wx + dx, wy + dy)
            self._walk_to(*stand)
            if self.reader.read_current_map() != before:
                return True                              # the walk itself stepped through the warp (Rocket Hideout B1F): done —
                                                         # probing on would walk the NEW map to this map's stand tiles
            if self._in_battle_now():
                return False                             # a wild/trainer battle started while probing: let go_to handle it
            if self.reader.read_player_pos() != stand:
                continue
            self.mgba.hold(btn, 20)
            self.mgba.tick(72)                       # let the warp fade finish
            if self.reader.read_current_map() != before:
                return True
        # A doormat is often 2+ warp tiles of which only ONE fires (Route 7's gate house: (11,5) fires, (11,6) does not — the graph lists
        # both): try the neighbouring warp tiles of the same mat the same way.
        seen = set(_seen or ()) | {(wx, wy)}
        try:
            mates = [w for w in self.tilemap.read_warps() if w not in seen and max(abs(w[0] - wx), abs(w[1] - wy)) <= 1]
        except Exception:
            mates = []
        for w in mates:
            seen.add(w)
            if self._probe_warp(w, seen):
                return True
        return False

    def _warp_exit_tile(self, warp: tuple[int, int]) -> tuple[int, int]:
        """Snap a routed warp tile to the DOOR CENTER of its doormat. A door spans
        several adjacent warp tiles but usually only the middle one actually warps —
        the map graph may list a side tile (the Poké Center exit lists (6,8) but only
        (7,8) warps), which walk_to can reach but never triggers, stalling forever.
        Returns the nearest door-center in the same cluster, or the tile unchanged."""
        from game.pathfinding import door_centers
        try:
            self.tilemap.refresh()
            warps = list(self.tilemap.read_warps())
            real = [w for w in warps if self.tilemap.is_real_warp(*w)]
        except Exception:
            return warp
        # Only tiles that lead where `warp` does may stand in for it: the S.S. Anne B1F's room door at (18,2) touches the staircase at (19,3), and the snap sent go_to back up and down forever.
        reader = getattr(self, "reader", None)
        if reader is not None:
            from knowledge.map_graph import MAP_WARPS
            leads = {(x, y): dest for x, y, dest in MAP_WARPS.get(tuple(reader.read_current_map()), [])}
            want = leads.get(tuple(warp))
            if want is not None:
                real = [w for w in real if leads.get(tuple(w), want) == want]
                warps = [w for w in warps if leads.get(tuple(w), want) == want]
        # The warp event list can name tiles the game never warps from (the Dept. Store 1F lists (1,15) and (3,15) next to the real exit (2,14), an arrow mat): aim for the
        # real mat — walking into the listed wall tile pressed Down about seventy times.
        wx, wy = warp
        if warp not in real and real:
            near = [w for w in real if max(abs(w[0] - wx), abs(w[1] - wy)) <= 1]
            if near:
                return min(near, key=lambda w: abs(w[0] - wx) + abs(w[1] - wy))
        pool = real if warp in real else warps
        centers = door_centers(pool)
        if not centers:
            return warp
        cx, cy = min(centers, key=lambda c: max(abs(c[0] - wx), abs(c[1] - wy)))
        # Only snap within the same doormat cluster; otherwise the graph tile is a standalone warp we should target directly.
        return (cx, cy) if max(abs(cx - wx), abs(cy - wy)) <= 1 else warp

    _GYM_RETRY_LEVELS = 8          # team-level total to gain after a loss in a gym before challenge_leader will walk in again

    def _level_cap_block(self) -> str:
        """Nuzlocke with NUZLOCKE_LEVEL_CAP: why a Leader / the League may not be fought with this party ('' = go ahead)."""
        if not self.nuzlocke:
            return ""
        cap, over = self.nuzlocke.over_cap(self.reader.read_party())
        if not over:
            return ""
        return (f"NUZLOCKE level cap L{cap}: " + ", ".join(f"{p.nickname or p.species_name} L{p.level}" for p in over)
                + " may not fight this. pc('deposit') them (or pc('swap') someone under the cap in) first.")

    def _gym_losses(self) -> dict:
        """{"bank/id": the team's level total when it blacked out in that gym} (recorded by main._handle_blackout)."""
        return (getattr(getattr(self, "ltm", None), "data", None) or {}).get("gym_losses") or {}

    def _rematch_floor(self, party) -> int:
        """The level grind() has to lift everybody to before challenge_leader() lets the team back to a Leader it lost to (0: no such rematch is waiting). A run was told nine times to
        grind() for Misty while grind() answered that the party was balanced."""
        from knowledge.leafgreen_data import GYM_MAP_LEADER, GYMS
        from knowledge.party import rematch_floor
        losses = self._gym_losses()
        if not losses:
            return 0
        bits = self.reader.read_badges()[1]
        won = {g["leader"] for g in GYMS if bits >> g["badge_bit"] & 1}
        total = sum(p.level for p in party)
        needs = [need for (b, m), who in GYM_MAP_LEADER.items() if (k := f"{b}/{m}") in losses and who not in won and (need := losses[k] + self._GYM_RETRY_LEVELS) > total]
        return rematch_floor([p.level for p in party], min(needs)) if needs else 0

    def _challenge_leader(self) -> str:
        """Start the fight with the current gym's Leader. Walks to the tile below
        the Leader (GYM_LEADER_APPROACH) and TALKS to them (face up + A) — the model
        kept facing the Leader without pressing A, so this does the interaction
        deterministically. Once the battle starts, attack with use_move."""
        from game.state import GameContext
        from knowledge.map_graph import MAP_KIND
        from knowledge.leafgreen_data import GYM_LEADER_APPROACH
        cur = self.reader.read_current_map()
        if self.reader.detect_context() == GameContext.IN_BATTLE:
            return "Already in a battle — attack with use_move."
        from knowledge.league_rooms import LEAGUE_NEXT, LEAGUE_ROOM_MAPS
        if tuple(cur) in LEAGUE_ROOM_MAPS:
            return f"This is an Elite Four room, not a Gym. {LEAGUE_NEXT}"
        if MAP_KIND.get(cur) != "gym":
            return "You're not in a gym. go_to the gym first."
        if (block := self._level_cap_block()):
            return block
        approach = GYM_LEADER_APPROACH.get(cur)
        if not approach:
            return ("I don't have this gym's Leader position — walk_to the Leader at "
                    "the top of the gym and press A to challenge them.")
        if (first := self._gym_trainers_first(tuple(cur))):
            return first
        # A previous loss in THIS gym (a blackout inside it, recorded by main._handle_blackout): do not walk in again until the team
        # has actually grown. A watched run lost to Erika, reloaded its pre-gym save and could only have repeated the same fight.
        lost_at = self._gym_losses().get(f"{cur[0]}/{cur[1]}")
        if lost_at:
            party = self.reader.read_party()
            now = sum(p.level for p in party)
            if now < lost_at + self._GYM_RETRY_LEVELS:
                from knowledge.party import rematch_floor
                goal = rematch_floor([p.level for p in party], lost_at + self._GYM_RETRY_LEVELS)
                return (f"You blacked out in this gym when your team's levels totalled {lost_at} (now {now}). Don't walk back into "
                        f"the same fight: train until the total reaches {lost_at + self._GYM_RETRY_LEVELS} — grind() with no level does it (it now lifts everybody under L{goal} to L{goal}) — "
                        f"then call challenge_leader() again.")
        # Under-levelled guard: a gym loss costs half your money and a long walk back.
        # Warn once per gym (a second consecutive call proceeds — the agent may judge
        # that it can win with type advantage).
        from knowledge.leafgreen_data import GYM_MAP_LEADER, GYM_ACE_LEVEL
        leader = GYM_MAP_LEADER.get(cur, "the Gym Leader")
        ace = GYM_ACE_LEVEL.get(leader)
        party = self.reader.read_party()
        top = max((p.level for p in party), default=0)
        if ace and top < ace - 2 and self._gym_warned != cur:
            self._gym_warned = cur
            return (f"Your highest-level Pokémon is L{top} but {leader}'s ace is L{ace} — "
                    f"you will likely lose. grind({ace - 1}) first (and heal()), or call "
                    f"challenge_leader() again to fight anyway.")
        lag = self._lagging_mons(party)
        if lag and self._balance_warned != cur:
            self._balance_warned = cur
            names = ", ".join(f"{p.species_name} L{p.level}" for _, p in lag)
            return (f"Your team is lopsided (top L{top}; lagging: {names}). Call grind() (no level) first so "
                    f"nobody is more than 7 levels under L{top} — you'll need backups if the lead faints "
                    f"or a move gets Disabled. Or call challenge_leader() again to fight anyway.")
        if cur == (9, 6):       # Vermilion: open the electric locks first (switches read from memory)
            res = self._solve_vermilion_switches()
            if not res.startswith(("Both", "The electric")):
                return res
        if (msg := self._gym_puzzle(cur, approach)):
            return msg
        from knowledge.leafgreen_data import GYM_MAP_LEADER
        self._set_boss_lead(GYM_MAP_LEADER.get(tuple(cur), ""))      # the best matchup against the leader leads (everywhere else the lowest viable one does)
        self._walk_to(*approach)
        # Face the Leader (they stand just NORTH of the approach tile) and talk.
        for _ in range(5):
            if self.reader.detect_context() == GameContext.IN_BATTLE:
                return f"A gym battle started (a gym trainer on the way, or {leader}) — attack with use_move, preferring a super-effective move. After winning, call challenge_leader() again until you hold the badge."
            self.mgba.tap("Up")     # face the Leader
            self.mgba.tap("A")      # talk → challenge
            self.mgba.tick(15)
            self._advance_to_control()   # advance the pre-battle dialogue
        if self.reader.detect_context() == GameContext.IN_BATTLE:
            return "The Gym Leader battle started — attack with use_move."
        return ("Approached the Leader but the battle didn't start — make sure you're "
                f"at {approach} facing them, then press A.")

    def _gym_trainers_first(self, gym: tuple) -> str:
        """Completionist: fight this Gym's trainers before its Leader — beating the Leader marks them all beaten and they are gone. Sweeps them (each battle is handed back to the
        model; challenge_leader() again resumes); '' when there are none left, in any other mode, or when they cannot be reached and the model has been told once. Never a wall: the
        model can still walk to the Leader and press A."""
        from agent.skills.sweep import LOW_HP
        from game.state import GameContext
        from knowledge import sweeps
        from knowledge.objectives import GYM_MAPS, LEADERS
        from knowledge.run_modes import COMPLETIONIST
        if self.run_mode != COMPLETIONIST or gym not in GYM_MAPS or self._gym_order_told == gym:
            return ""
        bit = GYM_MAPS.index(gym)

        def unfought() -> list:
            return [f for f in sweeps.GYM_TRAINER_FLAGS[bit] if not self.reader.read_flag(f)]
        if self.reader.read_badges()[1] >> bit & 1 or not unfought() or self.reader.detect_context() != GameContext.OVERWORLD:
            return ""
        area, leader = sweeps.GYM_AREAS[bit], LEADERS[bit]
        out = self._sweep(area)
        self.poll_state()                                         # latch who was fought while the badge is still missing
        left = len(unfought())
        if self.reader.detect_context() == GameContext.IN_BATTLE:
            return (f"This Gym's trainers come first ({left} still unfought: beating {leader} marks them all beaten and they are gone). Play this battle, then call "
                    "challenge_leader() again.")
        if not left:
            return ""
        lead = next((p for p in self.reader.read_party() if p.max_hp), None)
        if lead and lead.hp_percent < LOW_HP:
            return f"{out} Then call challenge_leader() again (the Gym's trainers come before {leader})."
        self._gym_order_told = gym
        return (f"{left} of this Gym's trainers are still unfought and were not reached. {out} Beating {leader} would lose them: call challenge_leader() again to challenge anyway.")

    def _edge_into(self, edge: list, direction: str, dest: tuple, region: str) -> list:
        """The edge tiles of this map whose step lands in part `region` of map `dest` (knowledge.map_regions; a connection shifts the far map by its offset)."""
        from knowledge.map_graph import region_at
        from knowledge.map_regions import REGION_GRIDS
        rows = REGION_GRIDS.get(dest)
        shift = next((c["offset"] for c in self.tilemap.read_connections() if c["direction"] == direction and (c["map_bank"], c["map_id"]) == dest), None)
        if rows is None or shift is None:
            return []
        h, w = len(rows), len(rows[0])
        land = {"West": lambda x, y: (w - 1, y - shift), "East": lambda x, y: (0, y - shift),
                "North": lambda x, y: (x - shift, h - 1), "South": lambda x, y: (x - shift, 0)}[direction]
        return [c for c in edge if 0 <= land(*c)[0] < w and 0 <= land(*c)[1] < h and region_at(dest, *land(*c)) == region]

    def _go_to_map(self, direction: str, dest: tuple | None = None, region: str | None = None) -> str:
        """Cross the map connection on the given edge (walk to the edge gap, then
        step off). direction is a compass word/letter (N/S/E/W)."""
        direction = self._DIR_ALIAS.get(str(direction).strip().lower(), str(direction).title())
        if direction not in self._EDGE:
            return f"'{direction}' is not a valid edge (use North/South/East/West)."
        self.tilemap.refresh()
        conns = {c["direction"] for c in self.tilemap.read_connections()}
        if direction not in conns:
            msg = f"This map has no connection to the {direction} (edges: {', '.join(conns) or 'none'})."
            if not conns:                              # a building or a cave: it is left by a door, not over an edge
                from agent.exits import exit_line
                msg += " " + exit_line(tuple(self.reader.read_current_map()), tuple(self.reader.read_player_pos()), self.tilemap)
            return msg.strip()
        grid, w, h = self.tilemap.passable_grid(surf=self._surfing())
        if grid is None:
            return "Cannot read the map right now."
        side, step = self._EDGE[direction]
        if side == "top":      edge = [(x, 0) for x in range(w) if grid[0][x]]
        elif side == "bottom": edge = [(x, h - 1) for x in range(w) if grid[h - 1][x]]
        elif side == "left":   edge = [(0, y) for y in range(h) if grid[y][0]]
        else:                  edge = [(w - 1, y) for y in range(h) if grid[y][w - 1]]
        if not edge and not self._surfing() and self._can_surf():
            # The edge is open water: start Surf, then recompute the (now water-walkable) edge.
            self._use_hm("surf")
            if self._surfing():
                return self._go_to_map(direction)
        if not edge:
            return f"No walkable opening on the {direction} edge."
        # Only edge tiles whose neighbour exists in the destination map can cross (generated spans).
        from knowledge.map_regions import CONN_RANGES
        here = self.reader.read_current_map()
        spans = [rg for (m, d, dd), rg in CONN_RANGES.items()
                 if m == here and d == direction and (dest is None or dd == tuple(dest))]
        if spans:
            along = (lambda c: c[0]) if direction in ("North", "South") else (lambda c: c[1])
            narrowed = [c for c in edge if any(lo <= along(c) <= hi for lo, hi in spans)]
            edge = narrowed or edge
        from knowledge.map_graph import SEA_CROSSINGS
        safe = SEA_CROSSINGS.get((tuple(here[:2]), direction))
        if safe:                                          # water with dead ends behind it: cross only where the far side leads on
            edge = [c for c in edge if any(lo <= c[0] <= hi for lo, hi in safe)] or edge
        if region is not None and dest is not None:        # the far map is split and only one of its parts will do: cross where this edge lands in it
            edge = self._edge_into(edge, direction, tuple(dest), region) or edge
        px, py = self.reader.read_player_pos()
        # On a SPLIT map (Cerulean, Route 2/4, …) only edge tiles in the player's own region can be walked
        # to. The nearest-by-distance tile used to be in another region (Cerulean's north edge at (28,0) is a
        # separate pocket from the real road at x=22..24), so the walk failed and the "step off the edge" taps
        # below walked the player straight back through the door they had just left — the Pokémart loop.
        from knowledge.map_graph import region_at
        mine = region_at(tuple(here[:2]), px, py)
        if mine is not None:
            same = [c for c in edge if region_at(tuple(here[:2]), c[0], c[1]) == mine]
            edge = same or edge
        edge.sort(key=lambda c: abs(c[0] - px) + abs(c[1] - py))
        from game.state import GameContext
        start_map = self.reader.read_current_map()
        # Try tiles spread along the edge (the arrival tile in the next map may be blocked —
        # e.g. Cinnabar's north coast — so neighbouring tiles all fail together).
        tried: list = []
        reached_edge = False
        for ex, ey in edge:
            if any(abs(ex - tx) + abs(ey - ty) <= 2 for tx, ty in tried):
                continue
            if len(tried) >= 8:
                break
            tried.append((ex, ey))
            self._walk_to(ex, ey)
            if self.reader.read_current_map() != start_map:
                nb, ni = self.reader.read_current_map()
                return f"Crossed {direction} to {place_name((nb, ni))} at {self.reader.read_player_pos()}."
            # A wild battle/dialog interrupted the walk to the edge — bail so we
            # don't mash the step direction into a battle/dialog menu.
            if self.reader.detect_context() != GameContext.OVERWORLD:
                if self._question_up():
                    return self._question_message()
                ctx_now = self.reader.detect_context()
                text_up = ctx_now == GameContext.DIALOG_OPEN
                return (f"Interrupted while walking to the {direction} edge (a script's text box is open — advance_dialog(), then go_to again)." if text_up
                        else f"Interrupted while walking to the {direction} edge (context {ctx_now.name}).")
            if self.reader.read_player_pos() != (ex, ey):
                continue         # never reached this edge tile: don't mash the step key from wherever we are
            reached_edge = True
            for _ in range(5):   # step off the edge into the connected map
                self.mgba.tap(step)
                if self.reader.read_current_map() != start_map:
                    nb, ni = self.reader.read_current_map()
                    return f"Crossed {direction} to {place_name((nb, ni))} at {self.reader.read_player_pos()}."
        if (not self._surfing() and self._can_surf()
                and not self._surf_retry):
            # The land edge tiles lead into open water (a shore, not a crossing): Surf, retry.
            self._surf_retry = True
            try:
                self._use_hm("surf")
                if self._surfing():
                    return self._go_to_map(direction, dest)
            finally:
                self._surf_retry = False
        if not reached_edge:      # a watched run read "Reached the West edge" while standing at Route 20's EAST end: the sea is walled off in the middle
            return (f"Couldn't get to the {direction} edge from {self.reader.read_player_pos()}: no walkable path to any of its tiles (something splits this map — water, a wall, a boulder).")
        return f"Reached the {direction} edge but could not cross."
