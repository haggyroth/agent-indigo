"""quest('sweep <area>'): walk an area and finish it — every item ball, every trainer — reading what is left from the game's own flags (knowledge/sweeps.py, #366).

A driver, never an automatic one: the model asks for it. Travel, walking up to a trainer and picking up a ball are deterministic; every BATTLE is handed back to the model (the call ends,
`quest('sweep …')` again resumes — the flags say where it stands). It stops on a hurt lead instead of walking into the next fight, and skips what it cannot reach with a note."""
from agent.skills.sweep_routes import SweepRoutesMixin
from knowledge import sweeps
from knowledge.ferry import side_of
from game.constants import Addr
from game.state import GameContext

SWEEP_STEPS = 14               # targets handled per call: bounded, resumable
DUNSPARCE_TUNNEL = (2, 34)           # its layout is solid rock where the Nugget lies until the National Pokédex (ThreeIsland_DunsparceTunnel_OnTransition)
OUTDOOR_BANK = 3                # towns and routes
CHASES = 8                     # tries at catching a trainer that moves (Route 20's swimmers keep drifting): each is a fresh look at where it stands now
TALK_RETRIES = 3               # a talk's A can be dropped while the player is still settling from the walk: face and press again this many times before calling it a non-fighter
TALK_PRESSES = 30              # A presses a trainer's challenge may take to reach the battle (it needs 11+; the default of 10 stopped one short)
FAR_REGION_STEPS = 8           # a split map's other half this many routing steps away (Route 20's sealed east sea: round by Route 19) is travelled to by go_to, not by the pocket walker
LOW_HP = 0.45                  # below this the lead is hurt: say so instead of walking into the next trainer


class SweepMixin(SweepRoutesMixin):
    def _sweep_area(self, query: str):
        from knowledge.area_sweeps import AREAS
        q = str(query or "").strip().lower().replace("é", "e")
        hits = [a for a in AREAS if q and (a.lower().replace("é", "e") == q or q in a.lower().replace("é", "e"))]
        exact = [a for a in hits if a.lower().replace("é", "e") == q]
        pick = exact or hits
        return pick[0] if len(pick) == 1 else None, pick

    def _sweep_targets(self, area: str, skipped: set) -> list:
        """[(kind, flag, map, x, y)] of what is still open in `area`, in area map order. Hidden items count in a completionist run only (elsewhere pick_up_items takes the worthwhile ones)."""
        from knowledge.area_sweeps import AREAS
        flag = self.reader.read_flag
        d = AREAS[area]
        order = {m: i for i, m in enumerate(d["maps"])}
        rows = [("item", f, m, x, y) for f, m, x, y in d["item_pos"]] + [("trainer", f, m, x, y) for f, m, x, y in d["trainer_pos"]]
        if self._completion_run():
            rows += [("hidden", f, m, x, y) for f, m, x, y in sweeps.area_hidden(area)]
        rows = [r for r in rows if not flag(r[1]) and r[1] not in skipped]
        # Trainers a story event removes (Five Island's Rockets, when the warehouse boss falls — and the warehouse is part of the same sweep): the ones out of doors go first (the
        # whole warehouse waits, items too: its boss is fought on the way to them), and once the event has happened there is nobody left to chase.
        for hide, _name, members in d.get("vanish", []):
            if flag(hide):
                rows = [r for r in rows if not (r[0] == "trainer" and r[1] in members)]
            elif any(r[1] in members and r[2][0] == OUTDOOR_BANK for r in rows):
                indoors = {m for f, m, _x, _y in d["trainer_pos"] if f in members and m[0] != OUTDOOR_BANK}
                rows = [r for r in rows if r[2] not in indoors]
        return sorted(rows, key=lambda r: (order.get(r[2], 99), r[0] == "trainer"))

    def _sweep(self, query: str) -> str:
        from knowledge.area_sweeps import AREAS
        area, hits = self._sweep_area(query)
        call = f"quest('sweep {query}')"
        if area is None:
            names = ", ".join(AREAS)
            return (f"Which area? {len(hits)} match {query!r}: {', '.join(hits)}." if hits else f"No area called {query!r}.") + f" Areas: {names}."
        if self.reader.detect_context() != GameContext.OVERWORLD:
            return "Sweeping works from the open field — finish what is on screen first (advance_dialog / close_menus / the battle)."
        flag = self.reader.read_flag
        done, skipped, notes = [], set(), []
        pocketed: set = set()                         # targets whose sealed pocket we already tried to enter
        no_way_on: set = set()                        # targets the ladders from where we stood did not lead to: these go by go_to
        if self._sweep_memo is None:
            self._sweep_memo = {}
        memo = self._sweep_memo
        sig = self._sweep_sig()
        known = memo.get(area) if memo.get(area, (None,))[0] == sig else None
        out_of_reach: dict = dict(known[1]) if known else {}                     # {flag: note} out of reach for a known cause (a shut road, water) — nothing that opens a way has changed since
        skipped |= set(out_of_reach)
        if known and out_of_reach:
            notes.append(f"{len(out_of_reach)} still out of reach (nothing that opens a way has changed — no new badge, HM, key item or story event): "
                         + "; ".join(dict.fromkeys(out_of_reach.values())))
        self._sweep_memo_pending = (area, sig, out_of_reach)
        for _ in range(SWEEP_STEPS):
            if self.reader.detect_context() == GameContext.IN_BATTLE:
                return self._sweep_handoff(area, done, notes, call)
            lead = next((p for p in self.reader.read_party() if p.max_hp), None)
            targets = self._sweep_targets(area, skipped)
            if not targets:
                break
            here = tuple(self.reader.read_current_map())
            px, py = self.reader.read_player_pos()
            side = side_of(here)
            targets = sorted(targets, key=lambda t: side_of(t[2]) != side)      # this side of the water first: each crossing is a ferry ride
            local = [t for t in targets if tuple(t[2]) == here]
            pool = [t for t in local if t[0] != "trainer"] or local           # the safe things first: a ball never fights back
            kept = next((t for t in targets if t[1] == self._sweep_goal), None)
            kind, f, mp, x, y = kept if kept else (min(pool, key=lambda t: abs(t[3] - px) + abs(t[4] - py)) if pool else targets[0])
            self._sweep_goal = f
            if kind == "trainer" and lead and lead.hp_percent < LOW_HP:
                notes.append(f"{lead.nickname or lead.species_name} is at {lead.hp_percent:.0%} — heal() before the next trainer")
                break
            there = side_of(mp)
            if there != side:                            # no road runs between the islands: the Seagallop is the way
                out = self._ferry(str(there) if there else "vermilion")
                if self.reader.detect_context() == GameContext.IN_BATTLE:
                    return self._sweep_handoff(area, done, notes, call)
                if side_of(self.reader.read_current_map()) != there:
                    return self._sweep_wrap(area, done, notes, out, call)
                continue
            routed = self._sweep_route(area, targets, (kind, f, mp, x, y), call)      # the puzzle dungeons: their own planners get us beside the target
            if routed is not None:
                status, target, note = routed
                kind, f, mp, x, y = target
                self._sweep_goal = f
                if status == "battle":
                    return self._sweep_handoff(area, done, notes, call)
                if status == "wait":
                    return self._sweep_wrap(area, done, notes, note, call)
                if status == "moved":
                    continue
                if status == "no":
                    skipped.add(f)
                    self._sweep_goal = None
                    notes.append(note)
                    continue
            why = None if routed else self._gate_preview(mp, (x, y))
            if why:                                              # the road there is shut (Snorlax, no Bicycle, no Surf…): say so once and move on, instead of travelling to the gate and back
                from knowledge.navigation import MAP_NAMES
                shut = {t[1] for t in targets if self._gate_preview(t[2], (t[3], t[4])) == why} | {f}
                skipped |= shut
                self._sweep_goal = None
                notes.append(f"{len(shut)} left in {MAP_NAMES.get(tuple(mp), mp)} are not reachable yet: {why}")
                out_of_reach.update({g: notes[-1] for g in shut})
                continue
            if not routed and tuple(mp) != here and f not in no_way_on and self._pocket_is_ahead(tuple(mp), x, y):
                # We are already in the cave that leads to this target (a wild battle ended the last call partway up it). go_to the target's map would walk back out to its front
                # door and the pocket walk would start again from the bottom: with encounters on, the far end is never reached (Mt. Ember's Ultra Ball, up the Summit Path).
                if not self._enter_pocket(x, y, call, mp=tuple(mp)):
                    no_way_on.add(f)                  # not out of reach: travel there the ordinary way (Mt. Moon B2F's corner rooms need it)
                continue
            tgt_region = None if routed else self._target_region(tuple(mp), x, y)
            far_half = tuple(mp) == here and tgt_region is not None and self._region_steps(tuple(mp), x, y) >= FAR_REGION_STEPS
            if not routed and (tuple(mp) != here or far_half):
                # A target on a split map (Route 20's east sea, sealed from its west corridor) is reached through ITS half: aim at the region, or travel lands in the nearer, wrong one.
                # (A pocket a few steps away on this same map — a ladder, a Cut tree — stays with _enter_pocket below.)
                name = f"map:{mp[0]},{mp[1]}" + (f",{tgt_region}" if tgt_region is not None else "")
                out = (self._go_to_map_tuple(tuple(mp), name, call, region=tgt_region) if tgt_region is not None
                       else self._go_to_map_tuple(tuple(mp), name, call))
                if out:
                    return self._sweep_wrap(area, done, notes, out, call)
                continue
            if kind != "trainer":
                if kind == "item":
                    names, problem = self._pick_ball(x, y)
                else:
                    item, under = next((r[3], r[4]) for r in sweeps.open_hidden(mp, flag) if r[0] == f)
                    names, problem = self._take_hidden(f, x, y, item, under)
                if problem and self.reader.detect_context() == GameContext.IN_BATTLE:
                    return self._sweep_handoff(area, done, notes, call)          # a wild battle stopped the walk: not "unreachable" — the model plays it and the next call goes on
                if problem.startswith("couldn't reach") and f not in pocketed and self._enter_pocket(x, y, call):
                    pocketed.add(f)
                    continue                                   # arrived by the ladder that serves this pocket: look again from inside
                if problem:
                    skipped.add(f)
                    self._sweep_goal = None
                    why = self._unreachable_why(x, y) if problem.startswith("couldn't reach") else ""
                    notes.append(problem + why)
                    if why:
                        out_of_reach[f] = notes[-1]           # only a KNOWN cause is remembered (see the trainer case)
                elif flag(f):
                    self._sweep_goal = None
                    done.append(names)
                else:
                    skipped.add(f)                       # picked up something, but the flag did not set: do not loop on it
                    done.append(names)
            else:
                started, reached = self._talk_to_trainer(x, y)
                if self.reader.detect_context() == GameContext.IN_BATTLE:
                    return self._sweep_handoff(area, done, notes, call)          # the talk started it — or a trainer's line of sight got there first
                if not reached:
                    if f not in pocketed and self._enter_pocket(x, y, call):
                        pocketed.add(f)
                        continue
                    skipped.add(f)
                    self._sweep_goal = None
                    why = self._unreachable_why(x, y)
                    notes.append(f"couldn't reach the trainer at ({x},{y}){why}")
                    if why:
                        out_of_reach[f] = notes[-1]           # only a KNOWN cause is remembered: a plain miss may depend on where we stood (another floor, the wrong half of a split map)
                    continue
                if not flag(f):
                    skipped.add(f)                      # no battle came of it (they were not there, or are not a fighter): leave it, say so
                    self._sweep_goal = None
                    notes.append(f"the trainer at ({x},{y}) did not start a battle")
        return self._sweep_wrap(area, done, notes, "", call)

    def _target_region(self, mp: tuple, x: int, y: int):
        """The region tag of the tile (x, y) on map `mp` when its halves are sealed from each other by open sea (Route 20: 'E' / 'W'), else None. Pockets inside a cave or a route
        (Mt. Moon B2F's corner rooms, Route 15's upper path) are NOT this: they are entered from inside by _enter_pocket, and aiming go_to at their region broke Mt. Moon's sweep."""
        try:
            from knowledge.map_graph import ROUTE_20, node_for
            if tuple(mp) != ROUTE_20:
                return None
            node = node_for(mp[0], mp[1], x, y)
            return node[2] if len(node) == 3 else None
        except Exception:
            return None

    def _region_steps(self, mp: tuple, x: int, y: int) -> int:
        """Steps of the region route from the player to the tile (x, y) of this map's other half (0 when it is the same region or there is no route)."""
        try:
            from knowledge.map_graph import node_for, route_to
            cur = node_for(*tuple(self.reader.read_current_map()), *self.reader.read_player_pos())
            goal = node_for(mp[0], mp[1], x, y)
            return 0 if cur == goal else len(route_to(cur, goal) or [])
        except Exception:
            return 0

    def _trainer_live_pos(self, x: int, y: int) -> tuple[int, int]:
        """Where the trainer placed at (x, y) stands NOW: 74 of the game's 432 trainers walk or wander (Route 14's biker Lukas paces six tiles up and down), so the map's spawn tile is
        often empty — talking to it "did not start a battle". The map's object templates give the trainer's localId; the live object table gives its position (the spawn tile when it is not
        loaded yet)."""
        try:
            lid = next((l for l, _g, tx, ty, _f in self.reader.read_object_templates() if (tx, ty) == (x, y)), None)
            if lid is not None:
                return tuple(self.reader.read_objects_by_local(tuple(self.reader.read_current_map())).get(lid, (x, y)))
        except Exception:
            pass
        return x, y

    def _talk_to_trainer(self, x: int, y: int) -> tuple[bool, bool]:
        """Walk up to the trainer placed at (x, y) — following it if it moves — face it and press A. (battle started, got next to it)."""
        reached = False
        for _ in range(CHASES):
            tx, ty = self._trainer_live_pos(x, y)
            if not self._approach_adjacent(tx, ty):
                if self.reader.detect_context() == GameContext.IN_BATTLE:
                    return True, True
                continue                                                  # it may have stepped into a spot we can't stand next to: look again
            reached = True
            if self._trainer_live_pos(x, y) != (tx, ty):
                continue                                                  # it walked off while we came: follow
            talked = False
            for _ in range(TALK_RETRIES):
                self._wait_for_control()                                  # the walk's last step (or a dismount from the surf) is still settling: an A pressed now is dropped
                if self.reader.detect_context() == GameContext.IN_BATTLE:
                    return True, True                                     # its line of sight got there first
                px, py = self.reader.read_player_pos()
                face = self._facing_dir(px, py, tx, ty)
                if face:
                    self.mgba.tap(face)
                self.mgba.tap("A")
                self.mgba.tick(20)
                if self.reader.detect_context() != GameContext.OVERWORLD:
                    talked = True
                    break                                                 # the talk began (dialog or the battle fade)
            if self.reader.detect_context() == GameContext.IN_BATTLE:
                return True, True
            # A trainer's challenge runs ELEVEN or more A presses before the battle opens; the default ten gave up one short and called a fight "no battle".
            self._advance_to_control(tries=TALK_PRESSES)
            if self.reader.detect_context() == GameContext.IN_BATTLE or self._battle_begins():
                return True, True
            if talked and self._trainer_live_pos(x, y) == (tx, ty):
                return False, True                                        # it stood still, we talked, and no fight: it is not one (or is beaten)
        return False, reached

    def _wait_for_control(self, frames: int = 90) -> None:
        """Let the player settle into free control (OVERWORLD) — a walk's last step, a dismount — for up to `frames`."""
        for _ in range(frames // 10):
            if self.reader.detect_context() in (GameContext.OVERWORLD, GameContext.IN_BATTLE):
                return
            self.mgba.tick(10)

    def _battle_begins(self, frames: int = 40) -> bool:
        """The dialog ended: the battle fades in a few frames later, and for a moment the field looks free — look a little longer before calling it 'no battle'."""
        for _ in range(frames // 10):
            if self.reader.detect_context() == GameContext.IN_BATTLE:
                return True
            self.mgba.tick(10)
        return self.reader.detect_context() == GameContext.IN_BATTLE

    def _unreachable_why(self, x: int, y: int) -> str:
        """A known cause for not reaching (x, y): ' (across water — …)' when only water lies between and Surf can't be used yet, the Dunsparce Tunnel before it is dug out, else ''."""
        try:
            from game.pathfinding import find_path
            from knowledge.completion import NATIONAL_DEX_FLAG
            if tuple(self.reader.read_current_map()) == DUNSPARCE_TUNNEL and not self.reader.read_flag(NATIONAL_DEX_FLAG):
                return " (still in the rock — the tunnel is dug out once you have the National Pokédex: quest('national_dex'))"
            rocks = self._behind_rocks(x, y)
            if rocks:
                return rocks
            if self._can_surf():
                return ""
            sg, w, h = self.tilemap.passable_grid(surf=True)
            if sg is None or not (0 <= x < w and 0 <= y < h):
                return ""
            px, py = self.reader.read_player_pos()
            goal = {(x + dx, y + dy) for dx, dy in ((0, 1), (0, -1), (1, 0), (-1, 0))}
            msg = " (across water — Surf, which needs the Soul Badge; come back then)"
            if any(0 <= gx < w and 0 <= gy < h and sg[gy][gx] and find_path((px, py), (gx, gy), lambda a, b: sg[b][a], w, h) for gx, gy in goal):
                return msg
            water = [[bool(sg[yy][xx]) and bool(getattr(self.tilemap.read_tile(xx, yy), "is_water", False)) for xx in range(w)] for yy in range(h)]
            if _island(goal, self.tilemap.passable_grid()[0], water, w, h):
                return msg                                                # a little patch of land ringed by water (Route 12's TM48): only Surf lands there
        except Exception:
            pass
        return ""

    def _behind_rocks(self, x: int, y: int) -> str:
        """' (behind Rock Smash rocks — …)' when the party cannot smash and the only ways to (x, y) lead over this map's rocks and boulders (Kindle Road's Ether and Carbos, Mt. Ember's Fire Stone), else ''."""
        if self._party_knows(249) and self._has_hm_badge("Rock Smash"):
            return ""
        rocks = set(self.reader.read_map_objects_by_gfx([Addr.OBJ_GFX_ROCK_SMASH]))
        if not rocks:
            return ""
        blocks = rocks | set(self.reader.read_map_objects_by_gfx([Addr.OBJ_GFX_BOULDER]))
        grid, w, h = self.tilemap.passable_grid(surf=self._can_surf())
        if grid is None or not (0 <= x < w and 0 <= y < h):
            return ""
        px, py = self.reader.read_player_pos()
        goal = {(x + dx, y + dy) for dx, dy in ((0, 1), (0, -1), (1, 0), (-1, 0))}

        def reachable(shut: set) -> bool:
            seen, todo = {(px, py)}, [(px, py)]
            while todo:
                cx, cy = todo.pop()
                if (cx, cy) in goal:
                    return True
                for nxt in ((cx + 1, cy), (cx - 1, cy), (cx, cy + 1), (cx, cy - 1)):
                    nx, ny = nxt
                    if nxt not in seen and nxt not in shut and 0 <= nx < w and 0 <= ny < h and grid[ny][nx]:
                        seen.add(nxt)
                        todo.append(nxt)
            return False

        if reachable(blocks) or not reachable(set()):
            return ""
        return (" (behind Rock Smash rocks, and nobody in the party can break them — HM06 is from the man in Kindle Road's Ember Spa: quest('rock_smash') if you don't have it, "
                "then teach_move('HM06') and sweep again)")

    def _pocket_node(self, mp: tuple, tx: int, ty: int) -> tuple:
        """The region node of a target tile (bank, id, region) — of a tile beside it when the target itself is solid and carries none (Route 10's buried Super Potion, an item ball)."""
        from knowledge.map_graph import node_for
        goal = node_for(mp[0], mp[1], tx, ty)
        if len(goal) != 3:
            goal = next((n for n in (node_for(mp[0], mp[1], tx + dx, ty + dy) for dx, dy in ((0, 1), (0, -1), (-1, 0), (1, 0))) if len(n) == 3), goal)
        return goal

    def _pocket_is_ahead(self, mp: tuple, tx: int, ty: int) -> bool:
        """Are we indoors, on another map, with nothing but ladders and doors between here and the part of `mp` that holds (tx, ty)?"""
        from knowledge.map_graph import node_for, route_to
        here = tuple(self.reader.read_current_map())
        if OUTDOOR_BANK in (here[0], mp[0]) or here == tuple(mp):           # a town or route at either end: that is go_to's trip
            return False
        goal = self._pocket_node(mp, tx, ty)
        if len(goal) != 3:
            return False                                                 # not a split map: go_to arrives where the target is
        route = route_to(node_for(*here, *self.reader.read_player_pos()), goal)
        return bool(route) and all(step[0] == "warp" for step in route)

    def _enter_pocket(self, tx: int, ty: int, call: str, mp: tuple | None = None) -> bool:
        """The tile (tx, ty) is in a part of this map the walker cannot reach from where we stand (Mt. Moon B2F's corner rooms, a sealed room entered only by a ladder from a floor that is itself
        split, Route 15's upper path — in from Route 14 past a Cut tree): route over the REGION graph (knowledge.map_graph: split maps carry region tags, warps say which region they land in) from
        the region we are in to the target's region, one step (warp, map edge, Cut tree, water) at a time, replanning from wherever each step leaves us. True once we are in the target's region — or a battle interrupted (the loop head hands it to the model and the next call re-plans)."""
        from knowledge.map_graph import node_for, route_to
        goal = self._pocket_node(mp or tuple(self.reader.read_current_map()), tx, ty)
        if len(goal) != 3:
            return False                                                 # not a split map: no region knowledge to route with
        for _ in range(12):
            px, py = self.reader.read_player_pos()
            cur = node_for(*tuple(self.reader.read_current_map()), px, py)
            if cur == goal:
                return True
            route = route_to(cur, goal)
            if not route:
                return False
            kind, arg, nxt = route[0]
            if kind == "warp":
                if tuple(self.reader.read_player_pos()) == tuple(arg):
                    # already standing on it (the ladder we came by): walking "to" it does nothing — press into a directional warp, else step off and back on
                    if not self._press_on_warp(tuple(arg)):
                        grid, w, h = self.tilemap.passable_grid()
                        ax, ay = arg
                        off = next(((nx, ny) for nx, ny in ((ax, ay + 1), (ax, ay - 1), (ax + 1, ay), (ax - 1, ay))
                                    if grid is not None and 0 <= nx < w and 0 <= ny < h and grid[ny][nx]), None)
                        if off:
                            self._walk_to(*off)
                            if self.reader.detect_context() != GameContext.IN_BATTLE:
                                self._walk_to(*arg)
                else:
                    self._walk_to(*arg)                                  # onto the warp: the next map (or region) is on the other side
            elif kind == "connection":
                self._go_to_map(arg, dest=tuple(nxt[:2]), **({"region": nxt[2]} if len(nxt) == 3 else {}))   # out by a map edge and back in elsewhere: Route 15's upper path is entered from Route 14, past its Cut tree
            elif kind in ("cut", "surf", "snorlax"):
                self._walk_to(*arg)                                      # walk_to cuts / surfs on the way
            else:
                return False
            self._advance_to_control(tries=20)
            if self.reader.detect_context() == GameContext.IN_BATTLE:
                return True
        return False

    def _sweep_handoff(self, area: str, done: list, notes: list, call: str) -> str:
        return self._sweep_wrap(area, done, notes, f"A TRAINER/wild battle started — play it (use_move / switch_pokemon / use_item), then call {call} again to continue; the flags say where it stands.", call)

    def _sweep_sig(self) -> tuple:
        """What opens new ways: badges (HM use), key items (Bicycle, Silph Scope…), the field moves the party knows, and which of the router's gates are met right now — story flags included (a
        watched run caught Route 16's Snorlax and was told three more times that it was asleep: a flag alone changed). A target found out of reach stays skipped until one changes."""
        try:
            from knowledge.completion import NATIONAL_DEX_FLAG
            from knowledge.gates import all_reqs
            party_moves = frozenset(m for p in self.reader.read_party() for m in (p.move_ids or []) if m in (15, 57, 70, 148, 249))
            gates = tuple(bool(self._gate_ok(r)) for r in all_reqs())
            return (self.reader.read_badges()[1], tuple(sorted(self.reader.read_key_items())), party_moves, gates, bool(self.reader.read_flag(NATIONAL_DEX_FLAG)))
        except Exception:
            return (None,)

    def _sweep_wrap(self, area: str, done: list, notes: list, lead: str, call: str) -> str:
        pend = self._sweep_memo_pending
        if pend and pend[0] == area:
            self._sweep_memo[area] = (pend[1], {f: n for f, n in pend[2].items() if not self.reader.read_flag(f)})
            self._sweep_memo_pending = None
        prog = sweeps.progress(area, self.reader.read_flag)
        every = self._completion_run()
        parts = [lead] if lead else []
        if done:
            parts.append("Picked up: " + ", ".join(done) + ".")
        if notes:
            parts.append("Skipped / note: " + "; ".join(notes) + ".")
        left = sweeps.remaining(prog, hidden=every)
        done_text = " — every trainer, item ball and hidden item is done." if every else " — every trainer and item ball is done."
        left_text = f" — {left} left." if every else f" — {left} left (hidden items need the Itemfinder)."
        parts.append(sweeps.line(area, prog) + (left_text if left else done_text))
        if left and not lead:
            parts.append(f"Call {call} again to continue.")
        note = sweeps.missable_note(area, prog, self.reader.read_flag)
        return " ".join(parts) + (("\n" + note) if note else "")


def _island(starts, land, sea, w: int, h: int, limit: int = 60) -> bool:
    """Do the land tiles next to a target form a small patch (< `limit` tiles) that touches water — an island only Surf reaches? (pure)"""
    if land is None:
        return False
    seen, todo, wet = set(), [p for p in starts if 0 <= p[0] < w and 0 <= p[1] < h and land[p[1]][p[0]]], False
    while todo:
        x, y = todo.pop()
        if (x, y) in seen:
            continue
        seen.add((x, y))
        if len(seen) >= limit:
            return False
        for nx, ny in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if not (0 <= nx < w and 0 <= ny < h):
                continue
            if land[ny][nx]:
                todo.append((nx, ny))
            elif sea[ny][nx]:
                wet = True
    return bool(seen) and wet
