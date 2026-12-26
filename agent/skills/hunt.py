"""quest('hunt <species>'): go where a wild species lives and look until it shows — tall grass, cave floor, water, Rock Smash rocks or the right rod (knowledge/hunt.py, knowledge/hunt_spots.py).

The travel and the looking are deterministic; the catch is the model's. A wild Pokémon that is not the one hunted is run from, except one the model must see: a shiny, the roaming beast, a Nuzlocke's
catchable encounter, and (in a completionist run) a species not yet caught. Trainers are handed over. Bounded per call and resumable: the chosen spot is kept between calls."""
from game.constants import SPECIES_NAMES, Addr
from game.state import GameContext
from knowledge import hunt
from knowledge import sevii as sv
from knowledge.ferry import side_of
from knowledge.map_graph import MAP_WARPS, node_for, route_to

HUNT_STEPS = 300            # grass / water steps per call
HUNT_FLEES = 25             # other Pokémon run from per call: then report, so the model can change its mind
HUNT_CASTS = 20             # casts of the rod per call
ROCK_LAPS = 8               # times one call smashes every rock of a map and re-enters it
HUNT_SPOT_TRIES = 3         # spots one call may give up on (no road, no shore, no grass) before it reports
LOW_HP = 0.3                # a lead this hurt stops the hunt: a failed escape costs HP
REPEL_STEPS_VAR = 0x4020

_NEIGHBOURS = (("Right", 1, 0), ("Left", -1, 0), ("Down", 0, 1), ("Up", 0, -1))
_ROD_ITEMS = {"old rod": 262, "good rod": 263, "super rod": 264}
_HARD_STOPS = frozenset({"gated", "no_route", "no_walk", "unknown_destination"})       # go_to reasons that another call will not change


class HuntMixin:
    # ── choosing ────────────────────────────────────────────────────────────
    def _hunt_plan(self, sid: int) -> tuple[list, list]:
        here = tuple(self.reader.read_current_map())
        start = node_for(*here, *self.reader.read_player_pos())

        def distance(mp) -> int:
            way = route_to(start, mp)
            return len(way) if way is not None else 99
        keys = self.reader.read_key_items()
        return hunt.plan(sid, here=here, side_of=side_of, distance=distance, surf=self._can_surf(),
                         smash=self._party_knows(249) and self._has_hm_badge("Rock Smash"),
                         rods={rod for rod, item in _ROD_ITEMS.items() if item in keys}, tanoby=self.reader.read_flag(sv.FLAG_TANOBY_UNLOCKED))

    def _hunt(self, query: str = "") -> str:
        query = str(query or "").strip()
        if not query:
            return ("quest('hunt <species>') goes where a wild Pokémon lives (grass, cave, water, Rock Smash or a rod) and looks until it shows. "
                    + (hunt.here_line(self.reader.read_current_map()) or "Nothing wild on this map."))
        sid = hunt.species_by_name(query)
        if sid is None:
            return f"No wild Pokémon called {query!r} in LeafGreen (or the name fits several). quest('dex') says where every missing species comes from."
        name = SPECIES_NAMES[sid].title()
        call = f"quest('hunt {name.lower()}')"
        if self.reader.detect_context() == GameContext.IN_BATTLE:
            return "You're in a battle — finish it first."
        if self.reader.detect_context() != GameContext.OVERWORLD:
            return "A hunt works from the open field — finish what is on screen first (advance_dialog / close_menus)."
        self._hunt_fled = 0
        spots, blocked = self._hunt_plan(sid)
        if not spots:
            return f"You can't hunt {name} yet: {hunt.blocked_line(blocked)}."
        self._wear_off_repel()                        # before the trip: a Safari visit counts its steps
        if self.reader.detect_context() == GameContext.IN_BATTLE:
            return self._hunt_battle(sid, name, call) or f"Call {call} again."
        if self._hunt_spot and self._hunt_spot[0] == sid and self._hunt_spot[1] in spots:
            spots = [self._hunt_spot[1]] + [s for s in spots if s != self._hunt_spot[1]]
        failed = []
        for spot in spots[:HUNT_SPOT_TRIES]:
            self._hunt_spot = (sid, spot)
            result = self._hunt_at(sid, name, spot, call)
            if result[0] != "no":
                return result[1]
            failed.append(f"{hunt.describe(spot)}: {result[1]}")
        self._hunt_spot = None
        return f"Couldn't hunt {name}. " + " | ".join(failed) + f" (Other places: {', '.join(hunt.describe(s) for s in spots[HUNT_SPOT_TRIES:][:3]) or 'none'}.)"

    # ── one spot ────────────────────────────────────────────────────────────
    def _hunt_at(self, sid: int, name: str, spot: tuple, call: str) -> tuple[str, str]:
        """('done', message for the model) or ('no', why this spot will not do)."""
        mp, method = (spot[0], spot[1]), spot[2]
        if mp in hunt.SAFARI:
            if method == "grass":
                return "done", self._safari_hunt(name)
            if (msg := self._enter_safari_zone(call)):
                return "done", msg
        elif not self._ball_count():
            return "done", f"Buy balls first (shop()): there is nothing to catch {name} with."
        if (stop := self._hunt_travel(mp, call)) is not None:
            return stop
        if method == "grass":
            return self._hunt_on_foot(sid, name, spot, call)
        if method == "surf":
            return self._hunt_on_water(sid, name, spot, call)
        if method == "rock smash":
            return self._hunt_rocks(sid, name, spot, call)
        return self._hunt_with_rod(sid, name, spot, call)

    def _hunt_travel(self, mp: tuple, call: str) -> tuple[str, str] | None:
        """None once standing on `mp`."""
        here = tuple(self.reader.read_current_map())
        if here == mp:
            return None
        label = hunt.place(mp)
        if mp in hunt.SAFARI:
            from agent.skills.quests import FUCHSIA_CITY, SAFARI_ENTRANCE
            self._avoid_maps = (SAFARI_ENTRANCE, FUCHSIA_CITY)           # never walk out through the exit (it would end the visit)
        try:
            if side_of(mp) != side_of(here):
                out = self._ferry(str(side_of(mp)) if side_of(mp) else "vermilion")
                if self.reader.detect_context() == GameContext.IN_BATTLE:
                    return "done", out
                if side_of(self.reader.read_current_map()) != side_of(mp):
                    return ("done", out) if "again" in out else ("no", out)
            if tuple(self.reader.read_current_map()) == mp:
                return None
            self.last_trip_stop = None
            out = self._go_to_map_tuple(mp, f"map:{mp[0]},{mp[1]}", call)
        finally:
            self._avoid_maps = ()
        if out is None:
            return None
        if self.reader.detect_context() == GameContext.IN_BATTLE:
            return "done", out
        if (self.last_trip_stop or {}).get("reason") in _HARD_STOPS:
            return "no", out
        return "done", f"{out} (on the way to {label}) — call {call} again."

    # ── a wild battle ───────────────────────────────────────────────────────
    def _hunt_battle(self, sid: int, name: str, call: str) -> str | None:
        """None when there is no battle (or it was run from); else what to tell the model."""
        for _ in range(12):
            if self.reader.detect_context() not in (GameContext.TRANSITIONING, GameContext.DIALOG_OPEN):      # a rock's script is still running when its encounter starts
                break
            self.mgba.tick(20)
        if self.reader.detect_context() != GameContext.IN_BATTLE:
            return None
        if self.mgba.read32(Addr.BATTLE_TYPE_FLAGS) & Addr.BATTLE_TYPE_TRAINER:
            return self._quest_battle(call, "a battle")
        if self._in_safari_battle():
            return self._safari_encounter(sid, name, call)
        self._battle_settle(40)                       # the foe slot still holds the last foe until the first menu is up
        foe = self.reader.read_enemy_lead()
        found = (foe.species_name if foe else "a Pokémon").title()
        level = foe.level if foe else "?"
        lead = None
        if foe and foe.species_id == sid:
            caught = " (already in your Pokédex)" if self.reader.read_dex_owned(sid) else ""
            lead = f"★ A wild {found} (L{level}) — the one you're hunting{caught}! catch() it."
        elif self._wild_shiny() or self._protected_wild():
            lead = f"A wild {found} (L{level}) you should not run from appeared — deal with it."
        elif foe and self._completion_run() and self.reader.read_dex_owned(foe.species_id) is False:
            lead = f"A wild {found} (L{level}) appeared — not {name}, but it is not in your Pokédex: catch() it or flee_battle()."
        if lead is None:
            fled = self._flee_battle()
            if fled.startswith(self.FLEE_FAINTED):
                return f"Tried to run from a wild {found} (L{level}). {fled} When the battle is over, call {call} again."
            if self.reader.detect_context() != GameContext.IN_BATTLE:
                self._hunt_fled += 1
                return None
            lead = f"Couldn't run from a wild {found} (L{level}) — deal with it."
        return f"{lead} When the battle is over, call {call} again."

    def _hunt_stop(self, name: str, spot: tuple, call: str) -> str | None:
        """A reason to end the call between encounters: enough others run from, or a lead too hurt for more."""
        if self._hunt_fled >= HUNT_FLEES:
            return f"No {name} yet: ran from {self._hunt_fled} other Pokémon at {hunt.describe(spot)}. Call {call} again to keep looking."
        lead = next((p for p in self.reader.read_party() if p.max_hp and not p.is_fainted), None)
        if lead and lead.hp_percent < LOW_HP and (spot[0], spot[1]) not in hunt.SAFARI:
            return f"Your lead is at {lead.hp_percent:.0%} — heal(), then {call} again."
        return None

    def _hunt_none(self, name: str, spot: tuple, call: str, looked: str) -> str:
        repel = " A Repel is still active and hides weaker Pokémon." if self.reader.read_var(REPEL_STEPS_VAR) else ""
        return f"No {name} yet after {looked} at {hunt.describe(spot)} ({self._hunt_fled} others run from).{repel} Call {call} again to keep looking."

    # ── on foot and on water ────────────────────────────────────────────────
    def _hunt_step(self, tiles: set, warps: set) -> bool:
        """One step between neighbouring tiles of `tiles`, back and forth. False when no neighbour of the player is one."""
        here = tuple(self.reader.read_player_pos())
        order = sorted(_NEIGHBOURS, key=lambda n: (here[0] + n[1], here[1] + n[2]) != self._hunt_back)
        for button, dx, dy in order:
            to = (here[0] + dx, here[1] + dy)
            if to not in tiles or to in warps:
                continue
            for _ in range(2):                        # the first press may only turn
                self.mgba.tap(button)
                self.mgba.tick(4)
                if self.reader.detect_context() != GameContext.OVERWORLD or tuple(self.reader.read_player_pos()) != here:
                    self._hunt_back = here
                    self._paced += 1
                    return True
        return False

    def _hunt_walk(self, sid: int, name: str, spot: tuple, call: str, tiles_of, reachable_of) -> tuple[str, str]:
        """Pace over the encounter tiles `tiles_of()` returns, walking to the nearest reachable one first."""
        mp = (spot[0], spot[1])
        stuck = 0
        for _ in range(HUNT_STEPS):
            if (msg := self._hunt_battle(sid, name, call)):
                return "done", msg
            if self.reader.detect_context() != GameContext.OVERWORLD:
                self.mgba.tap("B")
                self.mgba.tick(20)
                continue
            if tuple(self.reader.read_current_map()) != mp:
                return "done", f"Left {hunt.place(mp)} while looking — call {call} again."
            if (msg := self._hunt_stop(name, spot, call)):
                return "done", msg
            self.tilemap.refresh()
            tiles, warps = set(tiles_of()) - self._npc_tiles(), self._warp_tiles()         # a trainer standing in the grass is not somewhere to walk
            if tuple(self.reader.read_player_pos()) in tiles and self._hunt_step(tiles, warps):
                stuck = 0
                continue
            stuck += 1
            if stuck > 4:
                return "no", "no patch there to walk on from here"
            here = tuple(self.reader.read_player_pos())
            reach = reachable_of()
            usable = sorted((t for t in tiles - warps if t != here and (reach is None or t in reach)
                             and any((t[0] + dx, t[1] + dy) in tiles for _b, dx, dy in _NEIGHBOURS)), key=lambda t: abs(t[0] - here[0]) + abs(t[1] - here[1]))
            if not usable:
                return "no", "nothing to walk on there can be reached from here"
            self._walk_to(*usable[min(stuck - 1, len(usable) - 1)])
        return "done", self._hunt_none(name, spot, call, f"{HUNT_STEPS} steps")

    def _hunt_on_foot(self, sid: int, name: str, spot: tuple, call: str) -> tuple[str, str]:
        return self._hunt_walk(sid, name, spot, call, lambda: self.tilemap.grass_tiles() or self.tilemap.land_encounter_tiles(), self._reachable_tiles)

    def _hunt_on_water(self, sid: int, name: str, spot: tuple, call: str) -> tuple[str, str]:
        if not self._surfing():
            out = self._surf()
            if (msg := self._hunt_battle(sid, name, call)):
                return "done", msg
            if not self._surfing():
                return "no", out

        def water() -> list:
            _grid, w, h = self.tilemap.passable_grid()
            return [(x, y) for y in range(h) for x in range(w) if self.tilemap.encounter_type(x, y) == 2]
        return self._hunt_walk(sid, name, spot, call, water, lambda: None)

    # ── Rock Smash ──────────────────────────────────────────────────────────
    def _hunt_rocks(self, sid: int, name: str, spot: tuple, call: str) -> tuple[str, str]:
        mp = (spot[0], spot[1])
        smashed_total = 0
        for _lap in range(ROCK_LAPS):
            rocks = [(x, y) for _l, gfx, x, y, _f in self.reader.read_object_templates() if gfx == Addr.OBJ_GFX_ROCK_SMASH]
            if not rocks:
                return "no", "there are no rocks to smash there"
            gone: set = set()
            while len(gone) < len(rocks):
                if (msg := self._hunt_stop(name, spot, call)):
                    return "done", msg
                px, py = self.reader.read_player_pos()
                rock = min((r for r in rocks if r not in gone), key=lambda r: abs(r[0] - px) + abs(r[1] - py))
                gone.add(rock)
                smashed_total += self._smash_rock(rock)
                if (msg := self._hunt_battle(sid, name, call)):
                    return "done", msg
                if tuple(self.reader.read_current_map()) != mp:
                    return "done", f"Left {hunt.place(mp)} while smashing rocks — call {call} again."
            if not smashed_total:
                return "no", "none of the rocks there can be reached from here"
            if not self._hunt_reenter(mp):                      # smashed rocks come back when the map is loaded again
                break
            if (msg := self._hunt_battle(sid, name, call)):
                return "done", msg
        return "done", self._hunt_none(name, spot, call, f"{smashed_total} rocks")

    def _smash_rock(self, rock: tuple) -> int:
        """Walk up to the rock at `rock` and smash it: 1 when it broke, 0 when it was already gone or cannot be reached."""
        if not self._approach_adjacent(*rock):
            return 0
        if rock not in self.reader.read_objects_by_gfx([Addr.OBJ_GFX_ROCK_SMASH]):
            return 0
        face = self._facing_dir(*self.reader.read_player_pos(), *rock)
        if not face:
            return 0
        for _ in range(3):
            self.mgba.tap(face)
            self.mgba.tick(8)
            self.mgba.tap("A")
            self.mgba.tick(40)
            if self._answer_field_yes():
                break
        for _ in range(20):                                     # the rock breaks, then the encounter (if any) fades in
            if self.reader.detect_context() == GameContext.IN_BATTLE:
                break
            self.mgba.tick(5)
        if self.reader.detect_context() == GameContext.IN_BATTLE:
            return 1
        return int(rock not in self.reader.read_objects_by_gfx([Addr.OBJ_GFX_ROCK_SMASH]))

    def _hunt_reenter(self, mp: tuple) -> bool:
        """Step through the nearest door / ladder of `mp` and back. False when there is none to use."""
        px, py = self.reader.read_player_pos()
        doors = sorted(((x, y, tuple(dest[:2])) for x, y, dest in MAP_WARPS.get(mp, []) if tuple(dest[:2]) != mp), key=lambda d: abs(d[0] - px) + abs(d[1] - py))
        for x, y, dest in doors[:3]:
            self._walk_to(x, y)
            if tuple(self.reader.read_current_map()) == mp:
                press = self.tilemap.warp_press(x, y) if tuple(self.reader.read_player_pos()) == (x, y) else None
                if press:
                    self.mgba.tap(press)
                    self._settle_after_warp()
            if tuple(self.reader.read_current_map()) == mp:
                continue
            self._go_to_map_tuple(mp, f"map:{mp[0]},{mp[1]}", "quest", mode="flee")
            return tuple(self.reader.read_current_map()) == mp
        return False

    # ── with a rod ──────────────────────────────────────────────────────────
    def _hunt_with_rod(self, sid: int, name: str, spot: tuple, call: str) -> tuple[str, str]:
        rod_id = _ROD_ITEMS[spot[2]]
        if self._surfing():
            return "no", "fishing is done from the shore: step onto land first"
        shore = self._shore_spot()
        if shore is None:
            return "no", "no shore with water to face can be reached from here"
        _x, _y, face = shore
        for cast in range(1, HUNT_CASTS + 1):
            if (msg := self._hunt_stop(name, spot, call)):
                return "done", msg
            self.mgba.tick(24)
            if self.reader.read_player_facing() != face:
                self.mgba.hold(face, 3)                      # turn to the water without stepping
                self.mgba.tick(12)
            out = self._cast_rod(rod_id)
            if out.startswith("failed:"):
                return "done", f"Couldn't fish: {out[7:]}."
            self._paced += 1                                 # casting stands still: tell the watchdog it is work
            if out == "battle" and (msg := self._hunt_battle(sid, name, call)):
                return "done", msg
            self._advance_to_control(tries=20)
        return "done", self._hunt_none(name, spot, call, f"{cast} casts")
