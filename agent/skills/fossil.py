"""quest('fossil [helix|dome|amber]'): revive a fossil at the Cinnabar Pokémon Lab (#362).

From the decomp (CinnabarIsland_PokemonLab_ExperimentRoom): the scientist at (12,3) lists the fossils you own and have not revived — a Mt. Moon fossil (Helix or Dome) first, the Old Amber
after it — and you pick one and say YES (the item is taken, REVIVE_STATE 1). It "takes time": entering the Lab's ENTRANCE map (the room's only door, (7,9)) moves the state to 2, and the
next talk to him gives the level 5 Pokémon (Omanyte / Kabuto / Aerodactyl; the party, or the PC when full) — flags REVIVED_HELIX 0x2ED / DOME 0x2EC / AMBER 0x2EE. One fossil at a time;
a one-time EITHER-OR between Helix and Dome is made at Mt. Moon (only one can be taken), not here. The nickname box is the model's (agent/skills/gift_nickname.py); `nonick` declines it."""
from game.constants import Addr
from game.state import GameContext

EXPERIMENT_ROOM, LAB_ENTRANCE = (12, 4), (12, 1)
VAR_REVIVE_STATE, VAR_WHICH_FOSSIL = 0x406A, 0x4069
IN_MACHINE = {1: "helix", 2: "dome", 3: "amber"}     # VAR_WHICH_FOSSIL: what he took (it keeps the last one once the Pokémon is collected)
FOSSILS = {                                          # key -> (name, species revived, got flag, revived flag)
    "helix": ("Helix Fossil", "Omanyte", 0x273, 0x2ED),
    "dome": ("Dome Fossil", "Kabuto", 0x272, 0x2EC),
    "amber": ("Old Amber", "Aerodactyl", 0x25E, 0x2EE),
}


class FossilMixin:
    def _fossil_pick(self, arg: str) -> str | None:
        flag = self.reader.read_flag
        owned = [k for k, (_n, _s, got, rev) in FOSSILS.items() if flag(got) and not flag(rev)]
        a = str(arg or "").strip().lower()
        if a:
            return next((k for k in FOSSILS if a in (k, FOSSILS[k][0].lower(), FOSSILS[k][1].lower()) or a in FOSSILS[k][0].lower()), None)
        return owned[0] if owned else None

    def _fossil(self, arg: str = "") -> str:
        words = str(arg or "").split()
        opts = [w for w in words if w.lower() in ("nonick", "defaults")]
        arg = " ".join(w for w in words if w not in opts)
        flag = self.reader.read_flag
        state = self.reader.read_var(VAR_REVIVE_STATE)
        key = self._fossil_pick(arg)
        if key is None:
            return ("No fossil to revive: you hold none that is not already revived (Helix / Dome Fossil: Mt. Moon B2F — one of the two; Old Amber: quest('old_amber')). "
                    "The Cinnabar Pokémon Lab does the revival.") if not str(arg or "").strip() else f"No fossil called {arg!r}: helix, dome or amber."
        name, species, got, rev = FOSSILS[key]
        requested = key
        call = f"quest('fossil {key}')"
        if flag(rev):
            return f"The {name} was already revived ({species}) — it is in your party or the PC."
        if state == 0 and not flag(got):
            return f"You do not have the {name} yet."
        if self.reader.detect_context() != GameContext.OVERWORLD:
            return "A revival works from the open field — finish what is on screen first (advance_dialog / close_menus / the battle)."
        if state in (1, 2) and (inside := IN_MACHINE.get(self.reader.read_var(VAR_WHICH_FOSSIL))):
            key = inside                              # an earlier call left a fossil in the machine: that one comes out first, whichever was asked for now
            name, species, got, rev = FOSSILS[key]
        notes = []
        if state == 0:
            if (msg := self._go_to_map_tuple(EXPERIMENT_ROOM, "map:12,4", call)):
                return msg
            if not self._talk_scientist():
                return f"Couldn't reach the Lab scientist at (12,3) — walk up, face him and press A, then call {call}."
            listed = [k for k, (_n, _s, g, r) in FOSSILS.items() if flag(g) and not flag(r)]
            want = listed.index(key) if key in listed else 0
            if not self._fossil_list_pick(want, rows=len(listed) + 1):
                self._menus.close_menus()
                return f"The scientist's fossil list did not open, so nothing was handed over — call {call} again."
            self._fossil_dialogue()
            if self.reader.read_var(VAR_REVIVE_STATE) != 1:
                return f"The scientist did not take the {name} — call {call} again."
            notes.append(f"handed over the {name}")
            state = 1
        if state == 1:
            # "go for a walk": enter the Lab's entrance map and come back — that moves the state to 2
            self._walk_to(7, 9)
            self._advance_to_control(tries=30)
            if (msg := self._go_to_map_tuple(EXPERIMENT_ROOM, "map:12,4", call)):
                return msg
            if self.reader.read_var(VAR_REVIVE_STATE) != 2:
                return f"The {name} is not ready yet — call {call} again after walking out of the Lab and back."
            notes.append("walked out and back")
            state = 2
        if state == 2:
            if tuple(self.reader.read_current_map()) != EXPERIMENT_ROOM and (msg := self._go_to_map_tuple(EXPERIMENT_ROOM, "map:12,4", call)):
                return msg
            if not self._talk_scientist():
                return f"Couldn't reach the Lab scientist — call {call} again."
            if (handoff := self._fossil_dialogue(species if self._gift_nick_wanted(opts) else "")):
                after = "" if key == requested else f"That one was already in the machine: call quest('fossil {requested}') afterwards for the other."
                return self._gift_nick_handoff(species, f"Revived the {name}: " + ", ".join([*notes, f"got the {species} (L5)"]) + ".", after)
            if not flag(rev):
                return f"The {species} did not arrive — call {call} again."
            notes.append(f"got the {species} (L5)")
        done = f"Revived the {name}: " + ", ".join(notes) + ". It is level 5 and needs levelling (grind balances it); the next fossil is a separate quest('fossil')."
        return done if key == requested else f"{done} It was already in the machine. {self._fossil(' '.join([requested, *opts]))}"

    def _fossil_list_pick(self, row: int, rows: int) -> bool:
        """Advance the scientist's text until his fossil list (`rows` long, "No" included) is taking input, put the cursor on `row` and press A. The list opens by itself when the last
        paragraph has printed, so an A timed by frame count picked row 0 at another text speed and handed over the Helix Fossil instead of the Old Amber: wait for the list itself."""
        live = False
        for _ in range(12):
            for _wait in range(6):
                self.mgba.tick(30)
                if self._menus.choice_live():
                    if self.mgba.read8(Addr.MENU_CURSOR + 2) != rows - 1:     # +2 = sMenu.maxCursorPos
                        return False                  # a list of another length than the flags promise: any A here would hand over a fossil nobody asked for
                    live = True
                    break
            if live or self.reader.detect_context() == GameContext.OVERWORLD:
                break
            self.mgba.tap("A")                        # a paragraph that waits for a press
        if not live:
            return False
        for _ in range(rows + 4):
            cur = self._menus.menu_cursor()
            if cur == row:
                break
            self.mgba.tap("Down" if cur < row else "Up")
            self.mgba.tick(12)
        if self._menus.menu_cursor() != row:
            return False
        self.mgba.tap("A")
        self.mgba.tick(40)
        return True

    def _talk_scientist(self) -> bool:
        """Walk up to the Lab scientist (local id 2) WHERE HE IS NOW — he wanders around his spot — face him and press A. True once a dialogue is open (the context left the free field)."""
        for _ in range(4):
            pos = self.reader.read_objects_by_local().get(2)
            if pos is None or not self._approach_adjacent(*pos):
                continue
            px, py = self.reader.read_player_pos()
            if self.reader.read_objects_by_local().get(2) != pos:
                continue                                              # he stepped while we walked: look again
            if (face := self._facing_dir(px, py, *pos)):
                self.mgba.tap(face)
            self.mgba.tap("A")
            self.mgba.tick(30)
            if self.reader.detect_context() != GameContext.OVERWORLD:
                return True
        return False

    def _fossil_dialogue(self, nickname_for: str = "") -> bool:
        """Play the rest of the scientist's script: after the list, A through the text and YES to the confirmation; when collecting (REVIVE_STATE 2), advance the text and say NO to the nickname —
        or, with `nickname_for` (the species coming out), stop at the nickname question and return True."""
        collecting = self.reader.read_var(VAR_REVIVE_STATE) == 2       # read now: the script clears it BEFORE it asks about a nickname
        owned = self._owned_count() if collecting and nickname_for else 0
        for _ in range(60):
            if collecting and nickname_for:
                given = self._owned_count() > owned
                if given and self._gift_nick_up():
                    return True
                if not (given and self.reader.detect_context() == GameContext.OVERWORLD):
                    self.mgba.tap("A")                # A never declines: if the box appears under it the naming screen opens, and that is handed over too
                    self.mgba.tick(25)
                    continue
            if self._menus.choice_live():
                self._menus.answer_prompt("no" if collecting else "yes")
                self.mgba.tick(30)
            elif self.reader.detect_context() == GameContext.OVERWORLD and (collecting or self.reader.read_var(VAR_REVIVE_STATE) != 0):
                break
            else:
                self.mgba.tap("B" if collecting else "A")           # B says NO to the nickname box even when it appears under the press
                self.mgba.tick(25)
        self._advance_to_control(tries=10)
        return False
