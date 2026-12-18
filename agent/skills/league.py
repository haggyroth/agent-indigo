"""quest('elite_four'): Indigo Plateau's Pokémon League — Lorelei, Bruno, Agatha, Lance, the Champion and the Hall of Fame.

From the decomp (PokemonLeague_*): the Center's north door (4,1) leads into Lorelei's room; entering a room plays a forced walk up and the door SEALS behind
you — no healing, no leaving, until the Champion. Each leader stands in the middle of the room (Lorelei / Bruno / Agatha at (6,5), Lance at (6,8), the
Champion at (6,8)); talking to one starts the battle, and winning opens the exit warp on the room's far wall. The Champion's win walks you on to the Hall of
Fame by script (Oak's speech, FLAG_SYS_GAME_CLEAR 0x82C) and then the credits. So the order is: PREP before the first door (heal, shop, save), then each
room: wait for the forced walk to end → walk to the tile in front of the leader → face + A → (the battle goes to the model, like the other quests) →
walk to the exit. The call resumes from whatever room it finds itself in."""
import tempfile
from pathlib import Path

from agent import events
from agent.skills.base import log_once
from game.state import GameContext
from knowledge.readiness import battles_total

CENTER_1F, EXTERIOR = (13, 0), (3, 9)
FLAG_VISITED_PLATEAU = 0x899      # FLAG_VISITED_INDIGO_PLATEAU — set on the first arrival; also what unlocks it as a Fly destination
HALL_OF_FAME = (1, 80)
FLAG_GAME_CLEAR = 0x82C
FLAG_DEFEATED_CHAMP = 0x4BC
FLAG_NETWORK_MACHINE = 0x844            # FLAG_SYS_CAN_LINK_WITH_RS: the Sevii chain's end — the League's rooms switch to the rematch trainers (TRAINER_ELITE_FOUR_*_2, TRAINER_CHAMPION_REMATCH_*)
CENTER_DOOR = (4, 1)                    # the north door of the Plateau's Pokémon Center: into Lorelei's room
# (map, defeated flag, tile in front of the leader, name, exit warp tile)
ROOMS = (
    ((1, 75), 0x4B8, (6, 6), "Lorelei", (6, 2)),
    ((1, 76), 0x4B9, (6, 6), "Bruno", (6, 2)),
    ((1, 77), 0x4BA, (6, 6), "Agatha", (6, 2)),
    ((1, 78), 0x4BB, (6, 9), "Lance", (6, 5)),
    ((1, 79), 0x4BC, (6, 9), "the Champion", (6, 2)),
)
ROOM_BY_MAP = {r[0]: r for r in ROOMS}
ITEM_LABELS_BY_ID = {24: "Revive", 20: "Max Potion"}
SAVE_SLOT = 3                            # the pre-door save. A loss needs no reload (and must not get one: it would discard the Exp the loss earned): the whiteout runs EventScript_ResetEliteFourEnd (every
                                         # FLAG_DEFEATED_* cleared), heals the party, takes some money and respawns at the Plateau's Center, so the quest just starts over


class LeagueMixin:
    nuzlocke = None        # a live NuzlockeRun (agent.nuzlocke) in a Nuzlocke run; class default for runs without one
    def _league_prep(self, call: str) -> str:
        """Before the first door: heal, restock, save. Returns a note for the final message."""
        notes = []
        heal = self._heal()
        notes.append("healed" if heal.startswith(("Healed", "Party is already")) else f"heal: {heal}")
        try:
            from knowledge.money import treasure_value
            if treasure_value(self.reader.read_bag()):                 # the Center's clerk buys treasure too: Max Potions are ¥2500 each
                sold = self._sell()
                notes.append(sold.split(".")[0] if sold else "sold treasure")
        except Exception:
            log_once("league.prep.sell", "league prep: selling treasure failed")
            notes.append("sell skipped")
        try:
            from knowledge.money import supply_purchases
            bought = []
            bag = self.reader.read_bag()
            for iid, qty in supply_purchases("elite_four", self.reader.read_money(), bag):      # Revives, then Max Potions, with the money we have
                res = self._shop_for(ITEM_LABELS_BY_ID[iid], qty)
                bought.append(res.split(".")[0] if res.startswith("Bought") else f"{ITEM_LABELS_BY_ID[iid]}: {res[:60]}")
            notes.append(", ".join(bought) if bought else "supplies already stocked (or no money)")
        except Exception:
            log_once("league.prep.shop", "league prep: buying supplies failed")
            notes.append("shop skipped")
        try:
            from agent.story import side_ctx
            from knowledge import story_beats as sb
            advice = sb.league_advice(self._story(), side_ctx(self.reader))          # optional work still open: advice, never a wall
            if advice:
                notes.append(advice)
        except Exception:
            log_once("league.side_quests", "league: side-quest advice skipped")
        ok = self.mgba.save_state(SAVE_SLOT)
        notes.append(f"state saved to slot {SAVE_SLOT}" if ok else "state save FAILED")
        events.emit("note", f"Elite Four prep: {', '.join(notes)}", log=False)
        return ", ".join(notes)

    def _finish_league_ending(self) -> str:
        """If the game is in what follows the Champion's defeat (game.league_ending), play it out, record the win and return what to tell the model; '' otherwise.
        Called between tool calls and at the top of each tick, never inside a skill: the credits are minutes of frames with no progress, which the skill watchdog would cut."""
        from game.league_ending import booting, ending_live, play_out
        mgba, reader = getattr(self, "mgba", None), getattr(self, "reader", None)
        ltm = getattr(self, "ltm", None)
        interrupted = ltm is not None and ltm.data.get("league_ending") is True       # a run was stopped part-way through: its checkpoint may sit in the boot frames
        live = ending_live(mgba, reader)
        if not live and not (interrupted and booting(reader)):
            return ""
        events.emit("note", "the Hall of Fame sequence: playing out the credits, Continue and the recap (no model calls)")
        if ltm is not None:
            ltm.data["league_ending"] = True
            ltm.save()
        finished = play_out(mgba, reader)
        reader.reset_caches()                       # the game reset and reloaded its save
        if ltm is not None and (finished or not ending_live(mgba, reader)):
            ltm.data["league_ending"] = False       # over, or it was never the ending at all (a new game under an old journal)
            ltm.save()
        if not finished:
            if not live:
                return ""
            return ("The Hall of Fame sequence (credits, title screen, recap) did not reach free control by itself. You did NOT lose: "
                    "press A through the title screen to Continue, then B to skip the recap.")
        self._league_room = None                    # out of the rooms by winning: the next quest('elite_four') must not read this as a whiteout
        self._trip = None
        if not self.reader.read_flag(FLAG_GAME_CLEAR):
            return "The recap is over and you have control again."
        d = self.ltm.data                           # the Hall of Fame saves the game (it is what Continue just loaded): without this the model is told it has never saved
        d["saved_badges"], d["saved_battles"] = d.get("badges_earned", 0), battles_total(d)
        if self.reader.read_flag(FLAG_NETWORK_MACHINE):
            if self.ltm.add_milestone("league_rematch", "beat the rematch League (the stronger teams)"):
                events.emit("milestone", "milestone: league_rematch — the Champion again, against the rematch teams")
        elif self.ltm.add_milestone("hall_of_fame", "beat the Pokémon League"):
            events.emit("milestone", "milestone: hall_of_fame — the Pokémon League is beaten, the game is cleared")
        self.ltm.save()
        return ("HALL OF FAME: you WON. The Elite Four and the Champion are beaten and the game is cleared. The credits, the Continue and the recap have been played for you, "
                "and you are back in control. This was not a loss: do not go back to re-run the League because of it.")

    def _load_slot(self, slot) -> str:
        """load_state: load a slot, except one that would undo the Hall of Fame (quest('elite_four') leaves a slot from before the League, and the journal would go on saying Champion).
        Whether it would is read from the loaded game itself, so the current game is kept aside first and put back."""
        reader = getattr(self, "reader", None)
        self._league_room = None                       # a reload is not a whiteout: whatever room the last call left us in belongs to the timeline being replaced (it would count as a League loss)
        failed = f"Load from slot {slot} FAILED — no saved state in that slot yet."
        if reader is None or not reader.read_flag(FLAG_GAME_CLEAR):
            ok = self.mgba.load_state(slot)
            if ok and reader is not None:
                reader.reset_caches()                  # RAM was replaced wholesale: no last-good value from the old timeline may answer for the new one
            return f"State loaded from slot {slot}." if ok else failed
        with tempfile.TemporaryDirectory(prefix="indigo-load-") as tmp:
            now = str(Path(tmp) / "current.ss1")
            if not self.mgba.save_state_file(now):
                return f"Slot {slot} was not loaded: the current game could not be kept aside to check that the slot does not undo the Hall of Fame."
            if not self.mgba.load_state(slot):
                return failed
            reader.reset_caches()
            if reader.read_flag(FLAG_GAME_CLEAR):
                return f"State loaded from slot {slot}."
            restored = self.mgba.load_state_file(now)
            reader.reset_caches()
        if not restored:
            return f"Slot {slot} is from before you beat the Champion, and the current game could not be put back after checking it. Look at the game before doing anything else."
        return (f"Slot {slot} was NOT loaded: it is from before you beat the Champion, and loading it would undo the Hall of Fame. Nothing has changed — carry on from here. "
                "(A state you save from now on loads normally.)")

    def _league_rematch_open(self) -> bool:
        """The second League run: the game is cleared and the Network Machine linked. The Hall of Fame script already reset the rooms' defeated flags (EventScript_ResetEliteFour), so the
        first-run walker below works unchanged; only the trainers (stronger) and the readiness bar differ."""
        return bool(self.reader.read_flag(FLAG_GAME_CLEAR) and self.reader.read_flag(FLAG_NETWORK_MACHINE))

    def _note_league_whiteout(self) -> bool:
        """Count a League whiteout the moment it can be seen: the last call left us in a room (`_league_room`) and we are now outside every room without a win behind us (the Hall of Fame, the
        Champion's flag, the cleared game). The only way out of a sealed room is a whiteout — the League reset and a respawn at the Center. It runs BEFORE anything reads `league_losses`
        (the level wall at the door in quest(), grind's depth floor): counting it only inside the walker's loop made the wall (and the loss advice) one loss behind, so the first retry
        after each loss was checked against the bar of the loss before. True when a loss was counted."""
        if self._league_room is None:
            return False
        here = tuple(self.reader.read_current_map())
        if here in ROOM_BY_MAP or here == HALL_OF_FAME or self.reader.read_flag(FLAG_DEFEATED_CHAMP):
            return False
        if self.reader.read_flag(FLAG_GAME_CLEAR) and not self._league_rematch_open():
            return False
        self._league_room = None
        n = self.ltm.add_league_loss()
        events.emit("note", f"Elite Four: lost in the League (#{n}) — the whole League is reset", log=False)
        return True

    def _get_elite_four(self, auto_trainers: bool = False) -> str:
        call = "quest('elite_four')"
        if self.reader.read_flag(FLAG_GAME_CLEAR) and tuple(self.reader.read_current_map()) not in (*ROOM_BY_MAP, HALL_OF_FAME) and not self._league_rematch_open():
            return ("The Pokémon League is beaten — you are the Champion and the game is cleared. The Elite Four and the Champion field much stronger teams (L63-75) once the Sevii Islands' "
                    "Network Machine is linked (quest('network_machine')); then quest('elite_four') runs the second League.")
        start = tuple(self.reader.read_current_map())
        if start in ROOM_BY_MAP:
            self._league_room = start                          # remembered even when the call only says "finish the battle": a whiteout from here is a loss
        if self.reader.detect_context() == GameContext.IN_BATTLE:
            return "You're in a battle — finish it first."
        if bin(int(self.reader.read_badges()[1])).count("1") < 8:
            return "The Pokémon League's door needs all eight badges."
        if start not in ROOM_BY_MAP and (block := self._level_cap_block()):        # at the door only: inside, the rooms are sealed
            return block
        prep = ""
        stuck, last = 0, None
        fly_tried = False
        for _ in range(120):
            if (b := self._hideout_fight(call, "the Pokémon League", auto_trainers)):
                return b
            if self.reader.detect_context() != GameContext.OVERWORLD:
                self._advance_to_control(tries=30)
            here = tuple(self.reader.read_current_map())
            pos = tuple(self.reader.read_player_pos())
            if here == HALL_OF_FAME or self.reader.read_flag(FLAG_DEFEATED_CHAMP):
                return self._league_finish(call)
            if self.reader.read_flag(FLAG_GAME_CLEAR) and here not in ROOM_BY_MAP and not self._league_rematch_open():
                self._league_room = None                       # outside the rooms with the game cleared: that is the way a WIN ends, and there is no League left to walk
                return "The Pokémon League is beaten — you are the Champion and the game is cleared. There is nothing left to do in quest('elite_four') now."
            self._note_league_whiteout()
            if here in ROOM_BY_MAP:
                _m, flag, stand, who, exit_tile = ROOM_BY_MAP[here]
                self._league_room = here
                state = (here, pos)
                stuck = stuck + 1 if state == last else 0
                last = state
                if stuck >= 5:
                    return f"Stuck in {who}'s room at {pos} — walk_to {stand if not self.reader.read_flag(flag) else exit_tile} by hand, then call {call} again."
                if self.reader.read_flag(flag):
                    self._walk_to(*exit_tile)                      # the door opened when they fell: through it
                else:
                    used = self._field_heal(max_uses=12, below=0.6) + self._field_cure() + self._field_pp()      # sealed in: the Bag is the only Center, so top the team up before this trainer
                    if used:
                        events.emit("note", f"Elite Four: healed from the Bag before {who}: {', '.join(used)}", log=False)
                    self._set_boss_lead("Gary" if who == "the Champion" else who)      # the best matchup against THIS trainer leads (not simply the strongest)
                    self._walk_to(*stand)
                    if tuple(self.reader.read_player_pos()) == stand:
                        self.mgba.tap("Up")
                        self.mgba.tick(10)
                        self.mgba.tap("A")
                        self.mgba.tick(40)
                        self._advance_to_control(tries=25)
                continue
            if here == CENTER_1F:
                if not prep:
                    prep = self._league_prep(call)
                self._walk_to(*CENTER_DOOR)
                continue
            if here == EXTERIOR:
                if (msg := self._hideout_travel("Pokemon Center", CENTER_1F, call, auto_trainers)):
                    return msg
                continue
            if not fly_tried:
                # Back from a blackout the way on is Victory Road again — whose boulder puzzles RESET when you leave the floor and which this driver cannot solve (the
                # chain looped 300 calls between Route 23 and the cave). Once the Plateau has been visited it is a Fly town: a Fly user takes the League's door directly.
                fly_tried = True
                if self.reader.read_flag(FLAG_VISITED_PLATEAU) and self._fly_to("Indigo Plateau").startswith("Flew"):
                    continue
            if (msg := self._hideout_travel("Indigo Plateau", EXTERIOR, call, auto_trainers)):
                return msg
        return f"Made progress in the Pokémon League — call {call} again to continue (it resumes from the room you are in)."

    def _league_finish(self, call: str) -> str:
        """The Champion is down: the game walks you into the Hall of Fame (Oak's speech) and rolls the credits. A and B carry it through; the flag is the proof."""
        for _ in range(60):
            if self.reader.read_flag(FLAG_GAME_CLEAR):
                break
            self.mgba.tap("A")
            self.mgba.tick(60)
        cleared = bool(self.reader.read_flag(FLAG_GAME_CLEAR))
        if cleared and self.reader.read_flag(FLAG_NETWORK_MACHINE):         # (the Network Machine needs the Hall of Fame first, so this is never the first run; the Hall of Fame script has reset the rooms' flags by now)
            if self.ltm.add_milestone("league_rematch", "beat the rematch League (the stronger teams)"):
                events.emit("milestone", "milestone: league_rematch — the Champion again, against the rematch teams")
            return ("You beat the rematch League and are the Champion again — back in the Hall of Fame. The game reset the five rooms for another run (the Hall of Fame script does it every time).")
        if cleared:
            if self.ltm.add_milestone("hall_of_fame", "beat the Pokémon League"):
                events.emit("milestone", "milestone: hall_of_fame — the Pokémon League is beaten, the game is cleared")
            return "You beat the Champion and entered the Hall of Fame — the game is cleared (FLAG_SYS_GAME_CLEAR). The credits come next and are played out for you."
        return f"The Champion is beaten but the Hall of Fame scene is still running — call {call} again."
