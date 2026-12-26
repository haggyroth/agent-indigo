"""quest('sevii_one_island' … 'network_machine' / 'national_dex' / 'berry_forest'): the post-game story on the Sevii Islands (#360).

Each driver is a small state machine over the game's own flags and vars (knowledge/sevii.py): it reads where the story stands, does the next step (ferry, walk, talk, play the scene out) and looks again,
so it resumes from anywhere — after a battle it hands back to the model, a whiteout, or a restart. The Yes/No boxes on the way all open on YES and every one of them is the story's next step, so a
scene is played out with A. Battles are the model's."""
from game.constants import Addr
from game.state import GameContext
from knowledge import sevii as sv
from knowledge.ferry import island_of_map
from knowledge.places import place_name

STEPS = 60          # story steps one call may take before handing back (the Tanoby Key alone is 30 pushes)
SCENE_PRESSES = 500  # A presses (20 frames each) a scripted scene may run — Celio's first meeting is the longest


class SeviiMixin:
    # ── reading ─────────────────────────────────────────────────────────────
    def _sv_flag(self, flag: int) -> bool:
        return bool(self.reader.read_flag(flag))

    def _sv_var(self, var: int) -> int:
        return self.reader.read_var(var)

    def _sv_map(self) -> tuple:
        return tuple(self.reader.read_current_map())

    def _sv_side(self, mp: tuple) -> int:
        return island_of_map(mp) or 0

    # ── moving and talking ──────────────────────────────────────────────────
    def _sv_settle(self, call: str, label: str) -> str | None:
        """Play out whatever scene is up until the player is free for a few beats; a battle is handed back."""
        quiet = 0
        for _ in range(SCENE_PRESSES):
            if (b := self._quest_battle(call, label)):
                return b
            if self.reader.detect_context() == GameContext.OVERWORLD:
                quiet += 1
                if quiet >= 4:          # a warp's ON_FRAME scene starts a moment after the fade ends
                    return None
                self.mgba.tick(20)
                continue
            quiet = 0
            if self.mgba.read32(Addr.GMAIN_CALLBACK2) in Addr.FULLSCREEN_MENU_CB2:
                self.mgba.tap("B")
            else:
                self.mgba.tap("A")
            self.mgba.tick(20)
        return f"A scene is still playing for {label} — call {call} again."

    def _sv_at(self, target: tuple, call: str, label: str, auto_trainers: bool = False) -> str | None:
        """Be on map `target`, by ferry and on foot; None once there (or once a scene on the way moved the story on)."""
        out = None
        for _ in range(4):
            here = self._sv_map()
            if here == target:
                return None
            want, have = self._sv_side(target), self._sv_side(here)
            if want != have:
                out = self._ferry(str(want) if want else "vermilion")
                if self._sv_side(self._sv_map()) != want:
                    return out
            else:
                out = self._go_to_map_tuple(target, f"map:{target[0]},{target[1]}", call, auto_trainers=auto_trainers)
                if self.reader.detect_context() == GameContext.IN_BATTLE:
                    return out
            before = self._sv_story()
            if (msg := self._sv_settle(call, label)):
                return msg
            if self._sv_story() != before:
                return None
        return None if self._sv_map() == target else (out or f"Didn't reach {label} yet — call {call} again.")

    def _sv_walk(self, tile: tuple, call: str, label: str) -> str | None:
        """Walk to `tile` on this map; None once there or once the walk left the map (a warp tile)."""
        start = self._sv_map()
        out = ""
        for _ in range(8):
            if self._sv_map() != start or tuple(self.reader.read_player_pos()) == tile:
                return None
            before = self._sv_story()
            out = self._walk_to(*tile)
            if (msg := self._sv_settle(call, label)):
                return msg
            if self._sv_story() != before:          # a trigger's scene changed the story: let the caller read it again
                return None
        if self._sv_map() != start or tuple(self.reader.read_player_pos()) == tile:
            return None
        return f"Couldn't walk to {tile} for {label}: {out} — call {call} again."

    def _sv_talk(self, tile: tuple, call: str, label: str) -> str | None:
        """Walk up to the person or thing at `tile`, face it, press A and play the scene out."""
        tx, ty = self._trainer_live_pos(*tile)
        if not self._approach_adjacent(tx, ty):
            interrupted = self.reader.detect_context() != GameContext.OVERWORLD      # a trainer spotting the player on the way (its "!" reads as a menu)
            if (msg := self._sv_settle(call, label)):
                return msg
            if not interrupted and not self._approach_adjacent(tx, ty):
                return f"Couldn't walk up to {label} at {tile} — walk next to it, face it and press A, then call {call}."
        self._wait_for_control()
        if (b := self._quest_battle(call, label)):
            return b
        if self.reader.detect_context() == GameContext.OVERWORLD:
            px, py = self.reader.read_player_pos()
            if (face := self._facing_dir(px, py, *self._trainer_live_pos(*tile))):
                self.mgba.tap(face)
                self.mgba.tick(8)
            self.mgba.tap("A")
            self.mgba.tick(30)
        return self._sv_settle(call, label)

    def _sv_story(self) -> tuple:
        """Everything a step can change: when it is the same after a step, the step did nothing."""
        flags = (sv.FLAG_DETOUR_FINISHED, sv.FLAG_RESCUED_LOSTELLE, sv.FLAG_NATIONAL_DEX, sv.FLAG_GOT_RUBY, sv.FLAG_RECOVERED_SAPPHIRE, sv.FLAG_SAPPHIRE_TAKEN, sv.FLAG_WAREHOUSE_OPEN,
                 sv.FLAG_CUT_DOTTED_HOLE, sv.FLAG_LORELEI_RESCUED, sv.FLAG_MT_EMBER_ROCKETS_GONE, sv.FLAG_PICKED_HM07, sv.FLAG_CAN_LINK_WITH_RS, sv.FLAG_TANOBY_UNLOCKED)
        vars_ = (sv.VAR_ONE_ISLAND, sv.VAR_CINNABAR, sv.VAR_CINNABAR_CENTER, sv.VAR_GAME_CORNER, sv.VAR_THREE_ISLAND, sv.VAR_MT_EMBER)
        return tuple(self._sv_flag(f) for f in flags) + tuple(self._sv_var(v) for v in vars_)

    def _sv_run(self, call: str, label: str, done, step) -> str | None:
        """Take story steps until done(): None when it is, else the message to hand back."""
        if self.reader.detect_context() == GameContext.IN_BATTLE:
            return "You're in a battle — finish it first."
        if (msg := self._sv_settle(call, label)):
            return msg
        stalled, last = 0, None
        for _ in range(STEPS):
            if done():
                return None
            if (msg := step()):
                return msg
            now = (self._sv_story(), self._sv_map(), tuple(self.reader.read_player_pos()))
            stalled = stalled + 1 if now == last else 0
            last = now
            if stalled >= 3:
                return f"{label}: no progress from here ({place_name(self._sv_map())}, tile {tuple(self.reader.read_player_pos())}) — call {call} again, or walk on by hand."
        return None if done() else f"Still working on {label} — call {call} again to continue."

    # ── One Island: Bill's sail and the Three Island detour ─────────────────
    def _sevii_detour_done(self) -> bool:
        return self._sv_flag(sv.FLAG_DETOUR_FINISHED) or self._sv_var(sv.VAR_ONE_ISLAND) >= 4

    def _get_sevii_one_island(self, auto_trainers: bool = False) -> str:
        call, label = "quest('sevii_one_island')", "the trip to One Island"
        if self._sevii_detour_done():
            return "The Sevii detour is finished: the islands are open (quest('ferry <island>'))."
        if (msg := self._sv_run(call, label, self._sevii_detour_done, lambda: self._sv_step_detour(call, label))):
            return msg
        home = "" if self._sv_flag(sv.FLAG_RESCUED_LOSTELLE) else " The way home is Lostelle's rescue: quest('berry_forest') (Bill sails you back once it is done)."
        return "Reached Three Island's port: the PC works again and the Tri-Pass covers One, Two and Three Island." + home

    def _sv_step_detour(self, call: str, label: str) -> str | None:
        stage = self._sv_var(sv.VAR_ONE_ISLAND)
        if stage == 0:
            if self._sv_side(self._sv_map()) == 1:          # landed with Bill: walking into the Center starts Celio's scene
                return self._sv_at(sv.ONE_CENTER, call, label)
            bill = self._sv_var(sv.VAR_CINNABAR)
            if bill == 0:
                return "Bill is not waiting yet: beat Blaine first (quest('blaine')), then call this again."
            if bill == 1 or self._sv_var(sv.VAR_CINNABAR_CENTER) == 1:
                return self._sv_at(sv.CINNABAR, call, label)
            if bill == 2:
                if (msg := self._sv_at(sv.CINNABAR_CENTER, call, label)):
                    return msg
                return self._sv_talk(sv.BILL_IN_CENTER, call, label)
            return "Bill is not on Cinnabar any more and the Tri-Pass was never given — this save's story is not one the driver knows."
        if self._sv_var(sv.VAR_GAME_CORNER) == 0:           # the Game Corner's scene sets the bikers up
            return self._sv_at(sv.TWO_GAME_CORNER, call, label)
        if self._sv_var(sv.VAR_THREE_ISLAND) < 4:
            if (msg := self._sv_at(sv.THREE_ISLAND, call, label)):
                return msg
            bikers = self._sv_var(sv.VAR_THREE_ISLAND)
            if bikers >= 4:
                return None
            spot = sv.BIKER_INTRO if bikers < 3 else sv.BIKER_FIGHT
            if tuple(self.reader.read_player_pos()) == spot:    # standing on the trigger's row already: step off and back on
                return self._sv_walk((spot[0], spot[1] + 2), call, label)
            return self._sv_walk(spot, call, label)
        if self._sv_map() == sv.THREE_PORT:                  # the flag is set on the way IN
            return self._sv_at(sv.THREE_ISLAND, call, label)
        return self._sv_at(sv.THREE_PORT, call, label)

    # ── Berry Forest: Lostelle, the Meteorite, the sail home ────────────────
    def _lostelle_done(self) -> bool:
        return self._sv_flag(sv.FLAG_RESCUED_LOSTELLE) and self._sv_var(sv.VAR_ONE_ISLAND) not in (1, 2) and self._sv_var(sv.VAR_CINNABAR) != 3

    def _get_berry_forest(self, auto_trainers: bool = False) -> str:
        call, label = "quest('berry_forest')", "Lostelle's rescue"
        if self._lostelle_done():
            return "Lostelle is already home."
        if not self._sevii_detour_done():
            return "Lostelle goes missing during the Sevii detour: quest('sevii_one_island') first."
        if (msg := self._sv_run(call, label, self._lostelle_done, lambda: self._sv_step_lostelle(call, label))):
            return msg
        return "Lostelle is home" + (" and Bill has sailed you back to Cinnabar." if self._sv_side(self._sv_map()) == 0 else ".")

    def _sv_step_lostelle(self, call: str, label: str) -> str | None:
        if not self._sv_flag(sv.FLAG_RESCUED_LOSTELLE):
            if (msg := self._sv_at(sv.BERRY_FOREST, call, label)):
                return msg
            return self._sv_talk(sv.LOSTELLE, call, label)        # the Hypno comes out mid-talk: a battle for the model
        stage = self._sv_var(sv.VAR_ONE_ISLAND)
        if stage == 1:
            if (msg := self._sv_at(sv.TWO_GAME_CORNER, call, label)):
                return msg
            return self._sv_talk(sv.LOSTELLES_DAD, call, label)
        if stage == 2:
            if (msg := self._sv_at(sv.ONE_CENTER, call, label)):
                return msg
            return self._sv_walk(sv.ONE_CENTER_FAREWELL, call, label)
        return self._sv_at(sv.CINNABAR, call, label)             # the goodbye scene on Cinnabar

    # ── the National Pokédex ────────────────────────────────────────────────
    def _national_dex_short(self) -> list[str]:
        """What Prof. Oak's scene still asks for, each with how to get it ([] = he is ready)."""
        caught = self.reader.read_pokedex()[0]
        short = []
        if not self._sv_flag(sv.FLAG_GAME_CLEAR):
            short.append("beat the Elite Four (quest('elite_four'))")
        if caught < sv.NEED_KANTO_CAUGHT:
            short.append(f"catch {sv.NEED_KANTO_CAUGHT - caught} more species ({caught}/{sv.NEED_KANTO_CAUGHT} caught; quest('dex'))")
        if not self._sv_flag(sv.FLAG_VISITED_ONE_ISLAND):
            short.append("visit One Island (quest('sevii_one_island'))")
        return short

    def _sv_before_rainbow_pass(self, what: str) -> str:
        """Why `what` cannot start yet, named at the end of the chain that can be acted on ('' once the Rainbow Pass is held). Each quest naming only the one before it
        cost four calls to learn that the answer was "catch six Pokémon"."""
        if self._rainbow_pass_held():
            return ""
        if self._sv_flag(sv.FLAG_NATIONAL_DEX):
            return f"{what} comes after Celio's Ruby and the Rainbow Pass: quest('sevii_ruby')."
        short = self._national_dex_short()
        if short:
            return f"{what} comes after the National Pokédex. Prof. Oak gives that once you: " + "; ".join(short) + ". Then quest('national_dex')."
        return f"{what} comes after the National Pokédex, and Prof. Oak is ready to give it: quest('national_dex')."

    def _get_national_dex(self, auto_trainers: bool = False) -> str:
        call, label = "quest('national_dex')", "the National Pokédex"
        done = lambda: self._sv_flag(sv.FLAG_NATIONAL_DEX)      # noqa: E731
        if done():
            return "You already have the National Pokédex."
        short = self._national_dex_short()
        if short:
            return "Prof. Oak gives the National Pokédex later: " + "; ".join(short) + "."

        def step():
            if (msg := self._sv_at(sv.OAKS_LAB, call, label)):
                return msg
            return None if done() else self._sv_talk(sv.PROF_OAK, call, label)

        if (msg := self._sv_run(call, label, done, step)):
            return msg
        return "Prof. Oak upgraded your Pokédex to the National Pokédex."

    # ── the Ruby ────────────────────────────────────────────────────────────
    def _rainbow_pass_held(self) -> bool:
        return self._sv_var(sv.VAR_ONE_ISLAND) >= 5

    def _get_sevii_ruby(self, auto_trainers: bool = False) -> str:
        call, label = "quest('sevii_ruby')", "Celio's Ruby"
        if self._rainbow_pass_held():
            return "Celio already has the Ruby: the Rainbow Pass reaches all seven islands."
        if not self._sv_flag(sv.FLAG_NATIONAL_DEX):
            return self._sv_before_rainbow_pass("Celio's Ruby")
        if self._sv_var(sv.VAR_ONE_ISLAND) in (0, 1, 2) or self._sv_var(sv.VAR_CINNABAR) in (1, 2):
            return "Finish the first Sevii trip before Celio asks for anything: quest('sevii_one_island'), then quest('berry_forest')."
        if (msg := self._sv_run(call, label, self._rainbow_pass_held, lambda: self._sv_step_ruby(call, label))):
            return msg
        return "Delivered the Ruby: Celio traded the Tri-Pass for the Rainbow Pass. Four to Seven Island are open (quest('ferry four') …). The Network Machine still needs the Sapphire."

    def _sv_step_ruby(self, call: str, label: str) -> str | None:
        here = self._sv_map()
        if not self._sv_flag(sv.FLAG_GOT_RUBY):
            if self._sv_var(sv.VAR_ONE_ISLAND) < 4:             # ask Celio: that opens the Ruby Path
                if (msg := self._sv_at(sv.ONE_CENTER, call, label)):
                    return msg
                return self._sv_talk(sv.CELIO, call, label)
            if here == sv.RUBY_PATH_B5F:
                return self._sv_talk(sv.RUBY, call, label)
            if here in sv.RUBY_PATH_DOWN:
                return self._sv_walk(sv.RUBY_PATH_DOWN[here], call, label)
            if here != sv.MT_EMBER:
                return self._sv_at(sv.MT_EMBER, call, label)
            if not self._sv_flag(sv.FLAG_MT_EMBER_ROCKETS_GONE):
                if self._sv_var(sv.VAR_MT_EMBER) == 1:          # walking up to the door starts the grunts' password scene
                    return self._sv_walk(sv.MT_EMBER_PASSWORD_SPOT, call, label)
                for grunt in sv.MT_EMBER_GRUNTS:                # talking to each starts its battle; both beaten, they leave
                    if (msg := self._sv_talk(grunt, call, label)):
                        return msg
                    if self._sv_flag(sv.FLAG_MT_EMBER_ROCKETS_GONE):
                        break
                return None
            return self._sv_walk(sv.RUBY_PATH_DOOR, call, label)
        if here in sv.RUBY_PATH_UP:
            return self._sv_walk(sv.RUBY_PATH_UP[here], call, label)
        if (msg := self._sv_at(sv.ONE_CENTER, call, label)):
            return msg
        return self._sv_talk(sv.CELIO, call, label)

    # ── the Sapphire ────────────────────────────────────────────────────────
    def _sapphire_done(self) -> bool:
        return self._sv_flag(sv.FLAG_RECOVERED_SAPPHIRE) or self._sv_var(sv.VAR_ONE_ISLAND) >= 6

    def _get_sevii_sapphire(self, auto_trainers: bool = False) -> str:
        call, label = "quest('sevii_sapphire')", "the Sapphire"
        if self._sapphire_done():
            return "You already recovered the Sapphire."
        if (why := self._sv_before_rainbow_pass("The Sapphire")):
            return why
        if not self._sv_flag(sv.FLAG_SAPPHIRE_TAKEN):
            if not self._sv_flag(sv.FLAG_LORELEI_RESCUED):
                return "A scientist blocks the Dotted Hole until Lorelei is rescued: quest('icefall_cave') first."
            if not self._sv_flag(sv.FLAG_CUT_DOTTED_HOLE) and not self._party_knows(sv.MOVE_CUT):
                return "The Dotted Hole's braille door opens to Cut: teach_move('Cut'), then call this again."
        if (msg := self._sv_run(call, label, self._sapphire_done, lambda: self._sv_step_sapphire(call, label))):
            return msg
        return "Recovered the Sapphire from Team Rocket's warehouse. Take it to Celio: quest('network_machine')."

    def _sv_step_sapphire(self, call: str, label: str) -> str | None:
        here = self._sv_map()
        if not self._sv_flag(sv.FLAG_SAPPHIRE_TAKEN):
            if here == sv.SAPPHIRE_ROOM:
                return self._sv_talk(sv.SAPPHIRE, call, label)    # the thief takes it and drops the password
            if here in sv.DOTTED_HOLE_DOWN:
                return self._sv_walk(sv.DOTTED_HOLE_DOWN[here], call, label)
            if (msg := self._sv_at(sv.RUIN_VALLEY, call, label)):
                return msg
            if not self._sv_flag(sv.FLAG_CUT_DOTTED_HOLE):
                return self._sv_cut_dotted_hole(call, label)
            return self._sv_walk(sv.DOTTED_HOLE_DOOR, call, label)
        if here in sv.DOTTED_HOLE_OUT:
            return self._sv_walk(sv.DOTTED_HOLE_OUT[here], call, label)
        if here == sv.WAREHOUSE:
            return self._sv_talk(sv.GIDEON, call, label)
        if (msg := self._sv_at(sv.FIVE_MEADOW, call, label)):
            return msg
        door = sv.WAREHOUSE_DOOR
        if not self._sv_flag(sv.FLAG_WAREHOUSE_OPEN):
            return self._sv_talk(door, call, label)
        return self._sv_walk(door, call, label)

    def _sv_cut_dotted_hole(self, call: str, label: str) -> str | None:
        if (msg := self._sv_walk(sv.DOTTED_HOLE_SPOT, call, label)):
            return msg
        self.mgba.tap("Up")
        self.mgba.tick(12)
        if (err := self._party_field_move(sv.MOVE_CUT)):
            return f"Couldn't use Cut on the braille door: {err}"
        self.mgba.tick(60)
        if (msg := self._sv_settle(call, label)):
            return msg
        for _ in range(30):                                  # the door opens a few seconds after the fade
            if self._sv_flag(sv.FLAG_CUT_DOTTED_HOLE):
                break
            self.mgba.tick(20)
        return self._sv_settle(call, label)

    # ── the Network Machine ─────────────────────────────────────────────────
    def _get_network_machine(self, auto_trainers: bool = False) -> str:
        call, label = "quest('network_machine')", "the Network Machine"
        done = lambda: self._sv_flag(sv.FLAG_CAN_LINK_WITH_RS)    # noqa: E731
        if done():
            return "The Network Machine is already linked."
        if not self._sapphire_done():
            if (why := self._sv_before_rainbow_pass("The Network Machine")):
                return why
            if not self._sv_flag(sv.FLAG_SAPPHIRE_TAKEN) and not self._sv_flag(sv.FLAG_LORELEI_RESCUED):
                return "Celio still needs the Sapphire, and a scientist blocks its cave until Lorelei is rescued: quest('icefall_cave')."
            return "Celio still needs the Sapphire: quest('sevii_sapphire')."

        def step():
            if self._sv_map() == sv.WAREHOUSE:
                return self._sv_walk(sv.WAREHOUSE_EXIT, call, label)
            if (msg := self._sv_at(sv.ONE_CENTER, call, label)):
                return msg
            return self._sv_talk(sv.CELIO, call, label)

        if (msg := self._sv_run(call, label, done, step)):
            return msg
        return "The Network Machine is linked: Cerulean Cave is open (quest('mewtwo')), the roaming beast is loose and the VS Seeker finds the strongest rematch teams."

    # ── Icefall Cave: HM07 Waterfall and Lorelei ────────────────────────────
    def _lorelei_done(self) -> bool:
        return self._sv_flag(sv.FLAG_LORELEI_RESCUED)

    def _has_hm07(self) -> bool:
        return self._sv_flag(sv.FLAG_PICKED_HM07) or self._party_knows(sv.MOVE_WATERFALL)

    def _get_icefall_cave(self, auto_trainers: bool = False) -> str:
        call, label = "quest('icefall_cave')", "Icefall Cave"
        if self._lorelei_done():
            return "Lorelei is already rescued and home on Four Island."
        if (why := self._sv_before_rainbow_pass("Icefall Cave")):
            return why
        had_hm = self._has_hm07()
        if had_hm:
            if not self._party_knows(sv.MOVE_WATERFALL):
                return ("HM07 Waterfall is in the TM Case: teach it to a Water type with teach_move('HM07', pokemon=…) (you choose what it forgets), then quest('icefall_cave') again — "
                        "the way to Lorelei is up the waterfall.")
            if not self._has_hm_badge("Waterfall"):
                return "Climbing the waterfall needs the Volcano Badge (quest('blaine'))."
        done = self._lorelei_done if had_hm else self._has_hm07
        if (msg := self._sv_run(call, label, done, lambda: self._sv_step_icefall(call, label))):
            return msg
        if not had_hm:
            return ("Got HM07 Waterfall from Icefall Cave. Teach it to a Water type with teach_move('HM07', pokemon=…) (you choose what it forgets), then quest('icefall_cave') again — "
                    "the way to Lorelei is up the waterfall.")
        return "Rescued Lorelei in Icefall Cave: she is home on Four Island, and the scientist has left Ruin Valley's Dotted Hole (quest('sevii_sapphire'))."

    def _sv_drop(self, drop: tuple, call: str, label: str) -> str | None:
        """Fall through thin ice: step onto it (it cracks), step back, step on again."""
        stand, ahead = drop
        if (msg := self._sv_walk(stand, call, label)):
            return msg
        here = self._sv_map()
        back = {"Right": "Left", "Left": "Right", "Up": "Down", "Down": "Up"}[ahead]
        for direction in (ahead, back, ahead):
            if self._sv_map() != here:
                break
            self.mgba.hold(direction, 12)
            self.mgba.tick(40)
            if (b := self._quest_battle(call, label)):
                return b
        for _ in range(20):
            if self._sv_map() != here:
                break
            self.mgba.tick(20)
        return self._sv_settle(call, label)

    def _sv_step_icefall(self, call: str, label: str) -> str | None:
        here = self._sv_map()
        x, y = self.reader.read_player_pos()
        climbing = self._has_hm07()                       # with the HM the way is up the waterfall; without it, down through the ice for it
        if here == sv.ICEFALL_BACK:
            return self._sv_walk(sv.ICEFALL_SCENE, call, label)
        if here == sv.ICEFALL_B1F:
            if y <= 4 and x <= 13:                       # north: under the west drop, the ladder up into the north-east
                return self._sv_walk(sv.LADDER_B1F_TO_NORTH_EAST, call, label)
            if x <= 12:                                  # the west pocket (a stray fall): back up
                return self._sv_walk(sv.LADDER_B1F_TO_WEST, call, label)
            return self._sv_walk(sv.LADDER_B1F_TO_HM07, call, label)
        if here == sv.ICEFALL_1F:
            north_east, hm_room = x >= 12 and y <= 10, x >= 11 and y >= 14
            if not climbing:
                if hm_room:
                    _what, problem = self._pick_ball(*sv.HM07_BALL)
                    if (msg := self._sv_settle(call, label)):
                        return msg
                    return f"Couldn't pick up HM07: {problem} — call {call} again." if problem and not self._has_hm07() else None
                return self._sv_drop(sv.ICE_DROP_NORTH_EAST if north_east else sv.ICE_DROP_WEST, call, label)
            if x <= 5 and y <= 13:                       # behind the upper door: the back room is just north
                return self._sv_walk(sv.ICEFALL_ROOM_DOOR, call, label)
            if north_east:
                return self._sv_drop(sv.ICE_DROP_NORTH_EAST, call, label)
            return self._sv_walk(sv.ICEFALL_LOWER_EXIT, call, label)
        if here == sv.ICEFALL_ENTRANCE:
            if not climbing:
                return self._sv_walk(sv.ICEFALL_LOWER_DOOR, call, label)
            if y <= 13:                                  # above the falls
                return self._sv_walk(sv.ICEFALL_UPPER_DOOR, call, label)
            if (msg := self._sv_walk(sv.WATERFALL_FOOT, call, label)):
                return msg
            if tuple(self.reader.read_player_pos()) != sv.WATERFALL_FOOT:
                return None
            out = self._use_hm("waterfall")
            if (msg := self._sv_settle(call, label)):
                return msg
            return None if out.startswith("Climbed") else out
        return self._sv_at(sv.ICEFALL_ENTRANCE, call, label)

    # ── the Tanoby Key: seven switches ──────────────────────────────────────
    def _get_tanoby_ruins(self, auto_trainers: bool = False) -> str:
        call, label = "quest('tanoby_ruins')", "the Tanoby Key"
        done = lambda: self._sv_flag(sv.FLAG_TANOBY_UNLOCKED)     # noqa: E731
        if done():
            return "The Tanoby Ruins' chambers are already open."
        if not self._rainbow_pass_held():
            return "Seven Island needs the Rainbow Pass: quest('sevii_ruby') first."
        if not self._party_knows(sv.MOVE_STRENGTH):
            return "The Tanoby Key room is a boulder puzzle: teach_move('Strength'), then call this again."
        if not self._has_hm_badge("Strength"):
            return "Pushing boulders needs the Rainbow Badge (quest('erika'))."
        if (msg := self._sv_run(call, label, done, lambda: self._sv_step_tanoby(call, label))):
            return msg
        return "Solved the Tanoby Key room: the seven chambers of the Tanoby Ruins are open (the Unown)."

    def _sv_step_tanoby(self, call: str, label: str) -> str | None:
        if self._sv_map() != sv.TANOBY_KEY:
            self._tanoby_push = None
            if (msg := self._sv_at(sv.SEVAULT_CANYON, call, label)):
                return msg
            if (msg := self._sv_walk(sv.TANOBY_KEY_DOOR, call, label)):
                return msg
            if self._sv_map() == sv.TANOBY_KEY:
                self._tanoby_push = 0
            return None
        n = self._tanoby_push
        if n is None or n >= len(sv.TANOBY_PUSHES):              # part-way through from some other time, or all pushes made and still shut: out and in again resets the room
            return self._sv_walk(sv.TANOBY_ROOM_EXIT, call, label)
        stand, direction = sv.TANOBY_PUSHES[n]
        if (msg := self._sv_walk(stand, call, label)):
            return msg
        if tuple(self.reader.read_player_pos()) != stand:
            self._tanoby_push = None
            return None
        self.mgba.tap(direction)                                 # turn to the boulder
        self.mgba.tick(8)
        if n == 0:                                               # Strength is asked for once per visit
            self.mgba.tap("A")
            self.mgba.tick(40)
            if (msg := self._sv_settle(call, label)):
                return msg
        self.mgba.hold(direction, 12)                            # one step is 16 frames: a longer press would push twice
        self.mgba.tick(60)
        if (msg := self._sv_settle(call, label)):                # a switch shakes the room
            return msg
        dx, dy = {"Up": (0, -1), "Down": (0, 1), "Left": (-1, 0), "Right": (1, 0)}[direction]
        # the player stays put when pushing; the boulder has moved one tile on
        moved = (stand[0] + 2 * dx, stand[1] + 2 * dy) in {tuple(b) for b in self.reader.read_objects_by_gfx([Addr.OBJ_GFX_BOULDER])}
        self._tanoby_push = n + 1 if moved else None
        return None
