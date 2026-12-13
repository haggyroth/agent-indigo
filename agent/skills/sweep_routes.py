"""How quest('sweep <area>') gets next to a target the ordinary walker and go_to cannot reach: Silph Co.'s card-key doors and teleport pads, the
Pokémon Mansion's statue switch, Victory Road's boulders, the Rocket Hideout's lift, Mt. Ember's Summit Path and the ladders and thin ice of Cerulean Cave and Icefall Cave (knowledge.cave_route). The first four use the planner the story quest for that dungeon already runs on
(knowledge.silph_route / mansion_route / vr_route, agent.skills.hideout); the sweep only supplies the goal: a tile beside the item ball or trainer.

`_sweep_route` returns None where the ordinary travel is enough, else (status, target, note):
  "there"  beside `target` (which may differ from the one asked for: the Card Key first, or a ball the boulders let us reach on the way) — pick up / talk
  "moved"  got closer or changed floor: look again
  "battle" a fight started: hand it to the model
  "wait"   travel stopped with `note` (a message for the model): end the call
  "no"     `target` cannot be reached now, `note` says why: skip it
"""
from agent.skills.mansion import FLAG_SWITCH_STATE, MANSION_1F
from game.state import GameContext
from knowledge import cave_route, mansion_route, silph_route, vr_route
from knowledge.mansion_data import FLOORS as MANSION_FLOORS
from knowledge.silph_data import FLOORS as SILPH_FLOORS
from knowledge.vr_data import FLOORS as VR_FLOORS

MANSION_DOOR = (8, 32)          # where the Mansion's front door lets you in
ROUTE_ACTIONS = 80              # planner actions per target per call: bounded, resumable
EMBER = (1, 97)                 # Mt. Ember's outside
EMBER_BALL = (38, 10)           # the ball on its upper ledge: reached from the Summit Path's exit, past two boulders
EMBER_CAVE = {EMBER: (14, 24), (1, 98): (11, 1), (1, 99): (39, 6), (1, 100): (11, 8)}     # map -> the next door up the Summit Path
EMBER_LEDGE_Y = 22              # rows above this, east of EMBER_LEDGE_X, are the ledge the path comes out on
EMBER_LEDGE_X = 24


class SweepRoutesMixin:
    def _sweep_route(self, area: str, targets: list, target: tuple, call: str):
        router = {"Silph Co.": self._route_silph, "Pokémon Mansion": self._route_mansion,
                  "Victory Road": self._route_victory, "Rocket Hideout": self._route_hideout,
                  "Kindle Road / Mt. Ember": self._route_ember, "Cerulean Cave": self._route_cave, "Four Island / Icefall Cave": self._route_cave}.get(area)
        return router(targets, target, call) if router else None

    def _route_travel(self, dest: tuple, call: str, target: tuple):
        """Travel to the dungeon's entrance floor before its planner takes over."""
        out = self._go_to_map_tuple(dest, f"map:{dest[0]},{dest[1]}", call)
        if self.reader.detect_context() == GameContext.IN_BATTLE:
            return "battle", target, ""
        return ("wait", target, out) if out else ("moved", target, "")

    def _route_ready(self) -> bool:
        """Is the field free to plan from? Clears a leftover text box; False when a battle is up."""
        if self.reader.detect_context() not in (GameContext.OVERWORLD, GameContext.IN_BATTLE):
            self._advance_to_control(tries=30)
        return self.reader.detect_context() == GameContext.OVERWORLD

    def _route_stopped(self, target: tuple, why: str):
        if self.reader.detect_context() == GameContext.IN_BATTLE:
            return "battle", target, ""
        return "no", target, why

    # ── Silph Co. ──────────────────────────────────────────────────────────────
    def _route_silph(self, targets: list, target: tuple, call: str):
        here = tuple(self.reader.read_current_map())
        if here not in SILPH_FLOORS:
            return self._route_travel(silph_route.SILPH_1F, call, target)
        if not self._has_card_key():                                    # every other room is behind its doors: the key's ball goes first
            target = next((t for t in targets if t[0] == "item" and tuple(t[2]) == silph_route.SILPH_5F and (t[3], t[4]) == silph_route.CARD_KEY_BALL), target)
        kind, _f, mp, x, y = target
        stands = {t for t, _b in silph_route.beside((x, y))}
        last, stuck = None, 0
        self._walk_avoid = self._silph_boss_tiles() or None             # the sweep never starts the rival's or Giovanni's scene: those are quest('silph_co')
        try:
            for _ in range(ROUTE_ACTIONS):
                if not self._route_ready():
                    return self._route_stopped(target, "something on screen stopped the walk")
                here, pos = tuple(self.reader.read_current_map()), tuple(self.reader.read_player_pos())
                if here == tuple(mp) and pos in stands:
                    return "there", target, ""
                opened = self._silph_open_flags()
                actions = silph_route.plan(here, pos, opened, silph_route.reach({tuple(mp): stands}), self._has_card_key(), avoid=self._silph_boss_tiles())
                if not actions:
                    why = "" if self._has_card_key() else ": behind a card-key door (the Card Key is on 5F)"
                    if not why and silph_route.plan(here, pos, opened, silph_route.reach({tuple(mp): stands}), True):
                        why = ": past your rival's or Giovanni's spot — quest('silph_co') fights them, then sweep again"
                    return "no", target, f"no way to the {kind} at ({x},{y}) on {SILPH_FLOORS[tuple(mp)]['name']}{why}"
                state = (here, pos, opened, actions[0])
                stuck = stuck + 1 if state == last else 0
                last = state
                if stuck >= 3:
                    return "no", target, f"stuck on the way to the {kind} at ({x},{y}) on {SILPH_FLOORS[tuple(mp)]['name']}"
                if actions[0][0] == "goto":
                    self._walk_far(actions[0][2])
                elif actions[0][0] == "unlock":
                    self._press_on_tile(actions[0][2], actions[0][3])
                else:
                    self._take_warp(pos, actions[0][2], actions[0][3], here)
        finally:
            self._walk_avoid = None
        return "moved", target, ""

    # ── Pokémon Mansion ────────────────────────────────────────────────────────
    def _route_mansion(self, targets: list, target: tuple, call: str):
        kind, _f, mp, x, y = target
        here = tuple(self.reader.read_current_map())
        if here not in MANSION_FLOORS:
            return self._route_travel(MANSION_1F, call, target)

        def beside(fl, a, b):
            return fl == tuple(mp) and abs(a - x) + abs(b - y) == 1

        def adjacent():
            return beside(tuple(self.reader.read_current_map()), *self.reader.read_player_pos())

        if not self._route_ready():
            return self._route_stopped(target, "something on screen stopped the walk")
        if adjacent():
            return "there", target, ""
        flag = 1 if self.reader.read_flag(FLAG_SWITCH_STATE) else 0
        before = (here, tuple(self.reader.read_player_pos()))
        if (mansion_route.plan(here, before[1], flag, goal=beside) is None
                and mansion_route.plan(MANSION_1F, MANSION_DOOR, flag, goal=beside) is not None):
            # a hole drops into rooms that only lead outdoors: out, and the next look comes back in by the front door
            acted = self._mansion_leave()
            if self.reader.detect_context() == GameContext.IN_BATTLE:
                return "battle", target, ""
            if acted and (tuple(self.reader.read_current_map()), tuple(self.reader.read_player_pos())) != before:
                return "moved", target, ""
        acted = self._mansion_exec(beside)
        if self.reader.detect_context() == GameContext.IN_BATTLE:
            return "battle", target, ""
        if adjacent():
            return "there", target, ""
        if acted and (tuple(self.reader.read_current_map()), tuple(self.reader.read_player_pos())) != before:
            return "moved", target, ""
        return "no", target, f"no way to the {kind} at ({x},{y}) with the statue switch and stairs from here"

    # ── Victory Road ───────────────────────────────────────────────────────────
    def _vr_stands(self, mp: tuple, x: int, y: int) -> set:
        """Tiles beside (x, y) that can reach it: a different elevation beside a ledge cannot talk or pick up."""
        f = vr_route.floor(mp)
        return {t for t in ((x, y + 1), (x, y - 1), (x + 1, y), (x - 1, y)) if 0 <= t[0] < f.w and 0 <= t[1] < f.h and f.step_ok(t, (x, y))}

    def _route_victory(self, targets: list, target: tuple, call: str):
        from agent.skills.victory import FLAG_HIDE_2F_BOULDER, STRENGTH_MOVE
        if tuple(target[2]) not in VR_FLOORS:
            return None                                                   # Route 23's own balls and hidden items: ordinary travel, out of the cave if need be
        if tuple(self.reader.read_current_map()) not in VR_FLOORS:
            return self._route_travel(vr_route.VR_1F, call, target)
        if not self._knows_move(STRENGTH_MOVE):
            return "no", target, "Victory Road's boulders need a Pokémon that knows Strength"
        last, stuck, resets = None, 0, 0
        for _ in range(ROUTE_ACTIONS):
            if not self._route_ready():
                return self._route_stopped(target, "something on screen stopped the walk")
            here, pos = tuple(self.reader.read_current_map()), tuple(self.reader.read_player_pos())
            if here not in VR_FLOORS:
                return "moved", target, ""
            boulders, pressed = self._vr_boulders(here), self._vr_pressed(here)
            act = None
            near = []                                                     # anything open that can be walked to right now is taken on the way
            for t in targets:
                if tuple(t[2]) == here:
                    tile = vr_route.walkable(here, pos, boulders, pressed, self._vr_stands(here, t[3], t[4]))
                    if tile is not None:
                        near.append((abs(tile[0] - pos[0]) + abs(tile[1] - pos[1]), t != target, t, tile))
            if near:
                *_order, t, tile = min(near)
                if pos == tile:
                    return "there", t, ""
                act = ("walk", tile)
            else:
                all_pressed = {fl: self._vr_pressed(fl) for fl in VR_FLOORS}
                act = vr_route.plan_to(here, pos, boulders, pressed, tuple(target[2]), self._vr_stands(tuple(target[2]), target[3], target[4]), all_pressed)
                if act is None:                                           # not by any short way: carry on along the cave's own order of play, which visits every part of it
                    revealed = not self.reader.read_flag(FLAG_HIDE_2F_BOULDER)
                    act = vr_route.plan(here, pos, boulders, pressed, revealed, all_pressed)
                    if act is None or (act[0] == "warp" and (here, tuple(act[1])) == vr_route.EXIT):
                        if resets or not (act := vr_route.reset_action(here, pos, boulders, pressed, revealed)):
                            return "no", target, f"no way to the {target[0]} at ({target[3]},{target[4]}) with the boulders as they are — walk out of Victory Road and back in to reset them"
                        resets += 1
            state = (here, pos, tuple(sorted(boulders)), act)
            stuck = stuck + 1 if state == last else 0
            last = state
            if stuck >= 4:
                return "no", target, f"stuck at {pos} in Victory Road on the way to the {target[0]} at ({target[3]},{target[4]})"
            self._in_puzzle = True                                        # walk_to must not push boulders of its own
            try:
                if act[0] == "walk":
                    self._vr_walk(here, pos, act[1], boulders, pressed)
                elif act[0] == "push":
                    if pos != tuple(act[1]):
                        self._vr_walk(here, pos, act[1], boulders, pressed)
                    else:
                        self._vr_push(act[1], act[2])
                else:
                    self._vr_warp(pos, act[1], act[2], here)
            finally:
                self._in_puzzle = False
        return "moved", target, ""

    # ── Rocket Hideout ─────────────────────────────────────────────────────────
    def _route_hideout(self, targets: list, target: tuple, call: str):
        """Only the lift: the walker crosses the spinner floors itself. Giovanni's half of B4F, and (until its Grunt is beaten) the south wing of B1F, are entered by it."""
        from agent.skills import hideout as h
        kind, _f, mp, x, y = target
        here = tuple(self.reader.read_current_map())
        if here not in h.HIDEOUT_MAPS:
            return None
        east = tuple(mp) == h.HIDEOUT_B4F and h.b4f_east(x, y)
        me_east = here == h.HIDEOUT_B4F and h.b4f_east(*self.reader.read_player_pos())
        wing = tuple(mp) == h.HIDEOUT_B1F and (x, y) == h.B1F_GRUNT and not (here == h.HIDEOUT_B1F and self._route_exists((x, y - 1)))
        if not (here == h.ELEVATOR or east or me_east or wing):
            return None
        if not self._route_ready():
            return self._route_stopped(target, "something on screen stopped the walk")
        if not self._has_lift_key():
            return "no", target, f"the {kind} at ({x},{y}) is past the elevator, which wants the Lift Key (quest('rocket_hideout') gets it)"
        if east and me_east:
            return None                                                   # already on that side: the ordinary walk
        if here == h.ELEVATOR:
            msg = self._ride_elevator("B4F" if east else ("B1F" if tuple(mp) == h.HIDEOUT_B1F else "B2F"), call)
        elif me_east or here == h.HIDEOUT_B2F or (here == h.HIDEOUT_B1F and self._route_exists(h.ELEVATOR_DOORS[h.HIDEOUT_B1F])):
            msg = self._walk_into_elevator(call)
        else:
            return self._route_travel(h.HIDEOUT_B2F, call, target)
        if self.reader.detect_context() == GameContext.IN_BATTLE:
            return "battle", target, ""
        return ("wait", target, msg) if msg else ("moved", target, "")

    # ── Mt. Ember ──────────────────────────────────────────────────────────────
    def _route_ember(self, targets: list, target: tuple, call: str):
        """Only the ball on the upper ledge: the walk there is up through the Summit Path's three floors (walk_to pushes the boulders at the top)."""
        kind, _f, mp, x, y = target
        if tuple(mp) != EMBER or (x, y) != EMBER_BALL:
            return None
        here = tuple(self.reader.read_current_map())
        if here not in EMBER_CAVE:
            return self._route_travel(EMBER, call, target)
        px, py = self.reader.read_player_pos()
        if here == EMBER and py < EMBER_LEDGE_Y and px > EMBER_LEDGE_X:
            return None                                                   # on the ledge: the ordinary pick-up
        if not self._route_ready():
            return self._route_stopped(target, "something on screen stopped the walk")
        before = (here, (px, py))
        msg = self._walk_to(*EMBER_CAVE[here])
        if self.reader.detect_context() == GameContext.IN_BATTLE:
            return "battle", target, ""
        if (tuple(self.reader.read_current_map()), tuple(self.reader.read_player_pos())) == before:
            return "no", target, f"no way up the Summit Path to the {kind} at ({x},{y}): {msg}"
        return "moved", target, ""

    # ── Cerulean Cave and Icefall Cave ─────────────────────────────────────────
    def _route_cave(self, targets: list, target: tuple, call: str):
        """Ladders and holes in the ice: take them one at a time until the target is on a part of a floor the walker can cross by itself."""
        kind, _f, mp, x, y = target
        here = tuple(self.reader.read_current_map())
        cave = cave_route.cave_of(mp)
        inside = cave_route.cave_of(here)
        if inside and inside != cave:                                     # the target is outside: out by the front door first, from whatever floor we are on
            goal_floor, goal = cave_route.entrance(inside), cave_route.way_out(inside)
        elif cave is None:
            return None
        elif inside != cave:
            return self._route_travel(cave_route.entrance(cave), call, target)
        else:
            goal_floor, goal = mp, (x, y)
        pos = tuple(self.reader.read_player_pos())
        broken = {(here, t) for t in self.tilemap.cracked_ice_tiles()}
        leg = cave_route.leg(here, pos, goal_floor, goal, broken)
        if leg == ():
            return None                                                   # this floor, this side: the ordinary walk
        cave = cave or inside
        if leg is None:
            return "no", target, f"no ladder or drop leads to the {kind} at ({x},{y}) in {cave}"
        if not self._route_ready():
            return self._route_stopped(target, "something on screen stopped the walk")
        how, _floor, tile, button = leg
        if how == "drop":
            msg = self._sv_drop((tile, button), call, f"the {kind} at ({x},{y})")
        else:
            # A ladder fires on the step ONTO it (and a stairway on its arrow), so stand beside it first — also when we are on it, having just arrived by it.
            dx, dy = {"Up": (0, -1), "Down": (0, 1), "Left": (-1, 0), "Right": (1, 0)}[button]
            beside = (tile[0] - dx, tile[1] - dy)
            msg = "" if pos == beside else self._walk_to(*beside)
            if tuple(self.reader.read_current_map()) == here and tuple(self.reader.read_player_pos()) == beside:
                self._take_warp(beside, tile, self.tilemap.warp_press(*tile), here)
        if self.reader.detect_context() == GameContext.IN_BATTLE:
            return "battle", target, ""
        if (tuple(self.reader.read_current_map()), tuple(self.reader.read_player_pos())) == (here, pos):
            return "no", target, f"stuck on the way to the {kind} at ({x},{y}) in {cave}: {msg}"
        return "moved", target, ""
