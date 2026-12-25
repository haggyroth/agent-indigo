"""HM field use: Surf (water), Cut (trees), Rock Smash (rocks), Strength (boulders).

All of them are "face the thing, press A, answer YES" in FRLG: the game itself checks that a party
Pokémon knows the move and that the badge is held, and says so if not. The driver does the
approach/facing, answers the prompt (MenuDriver) and CONFIRMS the outcome (surfing flag set /
the object despawned), like every other skill. Teaching an HM is teach_move (agent/skills/tmhm.py); Fly / Flash (party
sub-menus) are not covered here.
"""
from agent.skills.base import log_once
from knowledge.fly_spots import FLY_SPOTS  # noqa: F401  (re-exported: nav, the live harness and tests import it from here)
from game.constants import Addr
from game.state import GameContext

MOVE_LABEL = {148: 'Flash', 19: 'Fly'}

# name -> (move id, display name)
_HMS = {
    "surf": (57, "Surf"), "cut": (15, "Cut"),
    "rock smash": (249, "Rock Smash"), "rocksmash": (249, "Rock Smash"), "smash": (249, "Rock Smash"),
    "strength": (70, "Strength"),
    "flash": (148, "Flash"), "fly": (19, "Fly"),
    "dig": (91, "Dig"), "teleport": (100, "Teleport"),
    "waterfall": (127, "Waterfall"),
}
MB_WATERFALL = 0x13
# Moves that appear in the party sub-menu, in the game's own order (party_menu.h sFieldMoves).
_FIELD_MOVE_IDS = (148, 15, 19, 70, 57, 249, 127, 100, 91, 208, 135, 230)
# Fly destinations: name -> ((map bank, id), region-map grid cell (x, y), world-map flag).
_OBJECT_GFX = {"Cut": Addr.OBJ_GFX_CUT_TREE, "Rock Smash": Addr.OBJ_GFX_ROCK_SMASH,
               "Strength": Addr.OBJ_GFX_BOULDER}


# Badge bit (read_badges()[1]) each field move needs outside battle (party_menu.c: FLAG_BADGE01_GET + the field-move index; Surf's prompt: field_control_avatar.c).
_HM_BADGE_BIT = {"Flash": 0, "Cut": 1, "Fly": 2, "Strength": 3, "Surf": 4, "Rock Smash": 5, "Waterfall": 6}
_HM_BADGE_NAME = {"Flash": "Boulder", "Cut": "Cascade", "Fly": "Thunder", "Strength": "Rainbow", "Surf": "Soul", "Rock Smash": "Marsh", "Waterfall": "Volcano"}


class HMMixin:
    def _has_hm_badge(self, label: str) -> bool:
        """Is the badge that lets the field move `label` be used outside battle held? (Moves with no badge — Dig, Teleport — always True.)"""
        bit = _HM_BADGE_BIT.get(label)
        if bit is None:
            return True
        try:
            return bool(self.reader.read_badges()[1] >> bit & 1)
        except Exception:
            log_once("hm._has_hm_badge", "hm._has_hm_badge: tolerated failure (assuming the badge is held)")
            return True

    def _has_bicycle(self) -> bool:
        from agent.observation import _has_bike
        return _has_bike(self.reader)

    def _can_surf(self) -> bool:
        """A party Pokémon knows Surf AND the Soul Badge is held — without the badge the game never shows the Surf prompt, so every Surf attempt is wasted frames."""
        return self._party_knows(57) and self._has_hm_badge("Surf")

    def _party_knows(self, move_id: int) -> bool:
        try:
            return any(move_id in (p.move_ids or []) for p in self.reader.read_party())
        except Exception:
            log_once("hm._party_knows", "hm._party_knows: tolerated failure (continuing with a default)")
            return False

    def _answer_field_yes(self) -> bool:
        """Answer the field Yes/No ('Would you like to use X?') with YES, then clear the text. True once the prompt is behind us, including when a battle is up: smashing a rock
        can start an encounter, and an A pressed there opens FIGHT and attacks (a hunt knocked out the Pokémon it was looking for)."""
        for _ in range(8):
            if self.reader.detect_context() == GameContext.IN_BATTLE:
                return True
            if self._menus.choice_live():
                self._menus.answer_prompt("yes")
                self._advance_to_control(tries=30)
                return True
            self.mgba.tap("A")
            self.mgba.tick(20)
        return False

    def _use_hm(self, name: str) -> str:
        key = str(name).strip().lower()
        if key not in _HMS:
            return (f"'{name}' isn't supported. Field moves here: Surf, Cut, Rock Smash, Strength, Flash, Waterfall, Dig, Teleport "
                    f"(Fly is fly_to).")
        move_id, label = _HMS[key]
        if self.reader.detect_context() != GameContext.OVERWORLD:
            return "Only usable while walking around the overworld."
        if label in ("Dig", "Teleport"):
            from knowledge.escape import why_not
            blocked = why_not(label, self.reader.read_current_map())
            if blocked:
                return blocked
        if not self._party_knows(move_id):
            return (f"No Pokémon in your party knows {label}. Teach it with teach_move("
                    f"'{label}') (needs the HM item and the TM Case).")
        if not self._has_hm_badge(label):
            return (f"{label} needs the {_HM_BADGE_NAME[label]} Badge to use outside battle — you don't have it yet, so the game won't offer it "
                    f"(teaching it is fine; it works once you win that badge).")
        if label == "Flash":
            return self._flash()
        if label == "Waterfall":
            return self._waterfall()
        if label == "Fly":
            return "Use fly_to('<town>') — Fly needs a destination."
        if label in ("Dig", "Teleport"):
            return self._leave_by_move(label, move_id)
        if label == "Surf":
            if self._surf_active:
                return "Already looking for a shore to Surf from — no walkable way to one from here."
            self._surf_active = True
            try:
                return self._surf()
            finally:
                self._surf_active = False
        return self._use_on_object(label)

    def _waterfall(self) -> str:
        """Climb the waterfall straight ahead of a surfing player (the game only offers it facing north): face it, press A, answer YES."""
        px, py = self.reader.read_player_pos()
        self.tilemap.refresh()
        if not self._surfing() or self.tilemap.metatile_behavior(px, py - 1) != MB_WATERFALL:
            return "Waterfall climbs a fall from the water directly below it: use_hm('Surf'), walk_to the tile just under the falls, then use_hm('Waterfall')."
        self.mgba.tap("Up")
        self.mgba.tick(8)
        self.mgba.tap("A")
        self.mgba.tick(40)
        # The Yes/No opens on YES and the climb plays itself: A turns the text over, takes the YES and is ignored during the climb
        for _ in range(60):
            if self.reader.detect_context() in (GameContext.OVERWORLD, GameContext.IN_BATTLE):
                break
            self.mgba.tap("A")
            self.mgba.tick(30)
        x, y = self.reader.read_player_pos()
        return f"Climbed the waterfall to ({x},{y})." if y < py else "The waterfall wasn't climbed — try use_hm('Waterfall') again."

    # ── party sub-menu field moves (Flash, Fly) ─────────────────────────────
    def _party_field_move(self, move_id: int, who: str = "") -> str | None:
        """Start -> Pokémon -> a mon that knows `move_id` -> its sub-menu entry for the move -> A.
        The sub-menu is [SUMMARY, <field moves in move-slot order>, SWITCH, ITEM, CANCEL], so the entry
        index is computed, then reached by the live cursor. Returns an error string or None."""
        party = self.reader.read_party()
        slots = [i for i, p in enumerate(party) if move_id in (p.move_ids or [])]
        if who:
            t = self._pick_party(who, party)[0]
            slots = [t] if t is not None and t in slots else []
        if not slots:
            return f"No Pokémon in your party knows {MOVE_LABEL.get(move_id, move_id)}."
        slot = slots[0]
        res = self._menus.open_menu("Pokemon")
        if "screen open" not in res:
            return f"Couldn't open the party screen ({res})"
        self.mgba.tick(40)
        for _ in range(10):
            cur = self.mgba.read8(Addr.PARTY_FIELD_SLOT)
            if cur == slot:
                break
            self.mgba.tap("Down" if cur < slot else "Up")
            self.mgba.tick(14)
        if self.mgba.read8(Addr.PARTY_FIELD_SLOT) != slot:
            self._menus.close_menus()
            return "Couldn't move the party cursor."
        self.mgba.tap("A")
        self.mgba.tick(50)
        moves = list(party[slot].move_ids)
        idx = 1 + sum(1 for m in moves[:moves.index(move_id)] if m in _FIELD_MOVE_IDS)
        for _ in range(12):
            cur = self.mgba.read8(Addr.MENU_CURSOR)
            if cur == idx:
                break
            self.mgba.tap("Down" if cur < idx else "Up")
            self.mgba.tick(14)
        if self.mgba.read8(Addr.MENU_CURSOR) != idx:
            self._menus.close_menus()
            return "Couldn't reach the move in the Pokémon's menu."
        self.mgba.tap("A")
        self.mgba.tick(60)
        return None

    def _flash(self) -> str:
        if self.reader.read_flag(Addr.FLAG_SYS_FLASH_ACTIVE):
            return "Flash is already lighting the cave."
        err = self._party_field_move(148)
        if err:
            return err
        lit = False
        for _ in range(40):                          # the flag lands a second or so after the press
            lit = self.reader.read_flag(Addr.FLAG_SYS_FLASH_ACTIVE)
            if lit:
                break
            self.mgba.tick(20)
        for _ in range(30):                          # the light-up fade/animation takes a moment
            if self.reader.detect_context() == GameContext.OVERWORLD:
                break
            self.mgba.tick(20)
            self._advance_to_control(tries=2)
        if not lit:
            self._menus.close_menus()
        if lit:
            return "Used Flash — the cave is lit up."
        return "Flash had no effect here (it only works in a dark cave like Rock Tunnel)."

    def _leave_by_move(self, label: str, move_id: int) -> str:
        """Dig / Teleport: party sub-menu entry -> 'Escape from here and return to X?' (YES) -> the warp. Confirmed by the map
        changing; on failure the menus are closed so the model is back on the field."""
        from knowledge.navigation import MAP_NAMES
        start = self.reader.read_current_map()
        err = self._party_field_move(move_id)
        if err:
            return err
        if not self._answer_field_yes():
            self._menus.close_menus()
            return f"{label} didn't ask for confirmation — it can't be used here."
        for _ in range(40):
            self.mgba.tick(30)
            self._advance_to_control(tries=2)
            if self.reader.read_current_map() != start and self.reader.detect_context() == GameContext.OVERWORLD:
                break
        now = self.reader.read_current_map()
        if now == start:
            self._menus.close_menus()
            return f"{label} had no effect (still on the same map)."
        return f"Used {label}: now in {MAP_NAMES.get(tuple(now), now)}."

    def _fly_to(self, town: str) -> str:
        from knowledge.ferry import side_of
        key = str(town).strip().lower()
        key = key if key in FLY_SPOTS else next((k for k in FLY_SPOTS if key and key in k), "")
        if not key:
            return f"Can't fly to {town!r}. Choose from: {', '.join(k.title() for k in FLY_SPOTS)}."
        (dbank, did), (cx, cy), flag = FLY_SPOTS[key]
        if self.reader.detect_context() == GameContext.TRANSITIONING and (settle := getattr(self, "_settle_after_warp", None)):
            settle()                                        # still coming through a door
        if self.reader.detect_context() != GameContext.OVERWORLD:
            return "Fly only from the overworld."
        if not self.reader.read_flag(flag):
            return f"You haven't visited {key.title()} yet — Fly only goes to towns you've been to."
        if self.reader.read_current_map() == (dbank, did):
            return f"Already in {key.title()}."
        here = tuple(self.reader.read_current_map())
        if side_of(here):
            from knowledge.navigation import MAP_NAMES
            return (f"Fly can't cross the sea: the fly map on the Sevii Islands shows only the islands (nothing was pressed). go_to({MAP_NAMES.get((dbank, did), key.title())!r}) "
                    "takes the ferry back to Kanto.")
        if here[0] != 3:                             # map group 3 is every outdoor town and route (Kanto and the Sevii Islands); caves, special areas and buildings are the other groups, and Fly is refused in them
            from knowledge.navigation import MAP_NAMES
            way = (" From inside Victory Road: quest('victory_road') / go_to('Indigo Plateau') carry on through the cave, go_to('Route 22') walks back out." if here in {(1, 39), (1, 40), (1, 41)}
                   else " go_to(<an outdoor town or route>) leads out first.")
            return f"Fly only works outdoors — you're in {MAP_NAMES.get(here, here)}, and the game refuses it here (nothing was pressed).{way}"
        err = self._party_field_move(19)
        if err:
            if err.startswith("No Pokémon in your party knows"):
                from knowledge.team import hm_status
                knower, capable = hm_status(self.reader.read_party(), "Fly")
                err += (" teach_move('Fly')" + (f" to {capable[0]}" if capable else "") + " — HM02 is in your TM Case."
                        if self.reader.read_flag(0x238) else " HM02 Fly is a free gift in the Route 16 house just west of Celadon: quest('fly').")
            return err
        for _ in range(40):                          # the map screen fades in
            if self.mgba.read32(Addr.GMAIN_CALLBACK2) == Addr.REGIONMAP_CB2:
                break
            self.mgba.tick(15)
        if self.mgba.read32(Addr.GMAIN_CALLBACK2) != Addr.REGIONMAP_CB2:
            self._menus.close_menus()
            return "Fly couldn't be used here (indoors / not allowed) — go outside first."
        self.mgba.tick(40)
        # Clamp to the top-left corner, read its pixel origin, then step to the target cell.
        for _ in range(23):
            self.mgba.hold("Left", 2); self.mgba.tick(8)
        for _ in range(15):
            self.mgba.hold("Up", 2); self.mgba.tick(8)
        px0 = self.mgba.read16(Addr.FLYMAP_CURSOR_X) & 0x1FF
        py0 = self.mgba.read16(Addr.FLYMAP_CURSOR_Y) & 0xFF
        for _ in range(80):
            cell = (((self.mgba.read16(Addr.FLYMAP_CURSOR_X) & 0x1FF) - px0) // 8,
                    ((self.mgba.read16(Addr.FLYMAP_CURSOR_Y) & 0xFF) - py0) // 8)
            if cell == (cx, cy):
                break
            btn = "Right" if cell[0] < cx else "Left" if cell[0] > cx else "Down" if cell[1] < cy else "Up"
            self.mgba.hold(btn, 2)
            self.mgba.tick(12)
        if cell != (cx, cy):
            self._menus.close_menus()
            return f"Couldn't steer the map cursor to {key.title()} (ended at {cell})."
        self.mgba.tap("A")
        for _ in range(60):                          # fade out, warp, fade in
            self.mgba.tick(15)
            if self.reader.read_current_map() == (dbank, did) and self.mgba.read32(
                    Addr.GMAIN_CALLBACK2) == Addr.CB2_OVERWORLD:
                break
        self._advance_to_control(tries=20)
        if self.reader.read_current_map() == (dbank, did):
            from agent import events
            events.emit("hm_use", f"flew to {key.title()}")
            return f"Flew to {key.title()}."
        self._menus.close_menus()
        return f"Selected {key.title()} but didn't arrive (map {self.reader.read_current_map()})."

    # ── Surf ────────────────────────────────────────────────────────────────
    def _same_water(self, a: tuple, b: tuple, land: list, w: int, h: int) -> bool:
        """Do the two (shore tile, direction into the water) spots open onto the same body of water? Unknown reads as yes, which keeps the nearest shore."""
        from game.pathfinding import find_path
        both = self.tilemap.passable_grid(surf=True)[0]
        if both is None:
            return True
        start, goal = ((x + self._MOVE_DELTA[d][0], y + self._MOVE_DELTA[d][1]) for (x, y), d in (a, b))
        return find_path(start, goal, lambda x, y: both[y][x] and not land[y][x], w, h) is not None

    def _surf(self) -> str:
        if self._surfing():
            return "Already surfing."
        if self.reader.is_biking():
            self._use_bicycle()                          # Surf needs the player on foot
        t = self.tilemap
        t.refresh()
        grid, w, h = t.passable_grid()
        if grid is None:
            return "Can't read the map right now."
        px, py = self.reader.read_player_pos()
        spots = []                                   # (distance, shore tile, face dir toward water, is the shore elevation-3 land?)
        raised = set()                               # shores the game never offers Surf from: it asks for player elevation 3, and only stairs (0) and universal tiles (15) keep the height you came with
        for y in range(h):
            for x in range(w):
                if not grid[y][x]:
                    continue
                for face, (dx, dy) in (("Down", (0, 1)), ("Up", (0, -1)),
                                       ("Right", (1, 0)), ("Left", (-1, 0))):
                    ti = t.read_tile(x + dx, y + dy)
                    if ti is not None and ti.is_water and t.metatile_behavior(x + dx, y + dy) != 0x13:
                        here = t.read_tile(x, y)
                        spots.append((abs(x - px) + abs(y - py), (x, y), face, here is not None and here.elevation == 3))
                        if here is not None and here.elevation not in (0, 3, 15):
                            raised.add((x, y))
                        break
        # Walking to a raised shore to press A there is pure loss (Seafoam B4F's island: six of them, some forty steps of cave floor, and every wild battle on the way restarted the lot).
        nearest = [sp for sp in sorted(spots)[:6] if sp[1] not in raised]
        if self._surf_prefer and self._surf_prefer[0] not in raised and (not nearest or not self._same_water(nearest[0][1:3], self._surf_prefer, grid, w, h)):
            tile, face = self._surf_prefer               # the nearest water is another body than the one the route crosses: board where the route does
            nearest = [(0, tile, face, True)] + [sp for sp in nearest if sp[1:3] != (tile, face)]
        # The game only offers Surf from elevation-3 land (IsPlayerFacingSurfableFishableWater). Seafoam B4F's raised floor is elevation 4 almost everywhere, so its nearest shores never
        # show the prompt: once the nearest six fail, try the elevation-3 shores (a Victory Road / Route 23 crossing never gets here — its nearest shore works, exactly as before).
        extra = [sp for sp in sorted(spots) if sp[3] and sp not in nearest][:6]
        if self._surf_prefer and self._surf_prefer[0] not in raised and all(sp[1:3] != tuple(self._surf_prefer) for sp in nearest):
            nearest.append((0, *self._surf_prefer, True))    # near as the crow flies is not near on foot (the Safari Zone's lake behind its fence): the shore the planned route boards at can be walked to
        for n, (_d, (sx, sy), face, _e3) in enumerate(nearest + extra):
            second_pass = n >= len(nearest)
            if second_pass:
                self._surf_search += 1               # walking to a far shore may itself start Surf once, but this search must not recurse endlessly
            try:
                self._walk_to(sx, sy)
            finally:
                if second_pass:
                    self._surf_search -= 1
            if self.reader.detect_context() == GameContext.IN_BATTLE:
                return "A battle started on the way to the water."      # the other shores were tried one after the other during the battle, and the answer was "no reachable shore"
            if self.reader.read_player_pos() != (sx, sy):
                continue
            for _ in range(3):
                self.mgba.tap(face)                  # turn to the water (the first press only turns)
                self.mgba.tick(8)
                self.mgba.tap("A")
                self.mgba.tick(40)
                if self._answer_field_yes():
                    break
            if self._surfing():
                return (f"Surfing! You can now cross water with walk_to / go_to_map "
                        f"(from {(sx, sy)}). Stepping onto land ends it.")
        return "Couldn't start Surf — no reachable shore with water to face (or the prompt didn't appear)."

    # ── Cut / Rock Smash / Strength ─────────────────────────────────────────
    def _use_on_object(self, label: str) -> str:
        gfx = _OBJECT_GFX[label]
        for _ in range(4):
            self.tilemap.refresh()
            _g, gw, gh = self.tilemap.passable_grid()
            # Objects of the NEIGHBOURING map are loaded too (their coords fall outside this map's
            # grid) — they can't be reached from here, so only consider ones on this map.
            objs = [o for o in self.reader.read_objects_by_gfx([gfx])
                    if 0 <= o[0] < gw and 0 <= o[1] < gh]
            if not objs:
                return (f"No {'tree' if label == 'Cut' else 'rock' if label == 'Rock Smash' else 'boulder'} "
                        f"in view to use {label} on.")
            px, py = self.reader.read_player_pos()
            ox, oy = min(objs, key=lambda o: abs(o[0] - px) + abs(o[1] - py))
            if not self._approach_adjacent(ox, oy):
                return f"Couldn't reach the {label} target at ({ox},{oy})."
            px, py = self.reader.read_player_pos()
            face = self._facing_dir(px, py, ox, oy)
            if not face:
                continue
            for _ in range(3):
                self.mgba.tap(face)
                self.mgba.tick(8)
                self.mgba.tap("A")
                self.mgba.tick(40)
                if self._answer_field_yes():
                    break
            self._advance_to_control(tries=20)
            if label == "Strength":
                return "Used Strength — boulders can be pushed now (walk into them)."
            if (ox, oy) not in self.reader.read_objects_by_gfx([gfx]):
                from agent import events
                events.emit("hm_use", f"used {label} at ({ox},{oy})")
                return f"Used {label}: cleared the obstacle at ({ox},{oy})."
        return f"Tried {label} but the obstacle is still there."
