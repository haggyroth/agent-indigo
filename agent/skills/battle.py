"""Battle skills: use_move, flee, catch, switch, use_item, and the
best-move auto-fight driver. See agent.lm_studio_client.AgentClient
(which inherits BattleMixin)."""
from agent.skills.base import log_once
from game.memory_reader import active_slot, sides
from game.state import can_battle, shown_name, true_species
import re
from collections import Counter


class BattleMixin:
    nuzlocke = None        # a live NuzlockeRun (agent.nuzlocke) in a Nuzlocke run; class default for runs without one


    def _battle_press(self, button: str) -> bool:
        """A battle-reliable press: wait until the game is idle (text finished /
        menu up), then hold long enough to register. Short taps are silently
        dropped during battle animations/printing. False = not pressed: the wait ran on into another screen, and the press was not meant for that one (the A that closes
        "Got away safely!" landed on the field: it picked up the hidden item the player was facing and left its text box open)."""
        from game.constants import Addr
        screen = self.mgba.read32(Addr.GMAIN_CALLBACK2)
        self._wait_idle()
        now = self.mgba.read32(Addr.GMAIN_CALLBACK2)
        if (screen == Addr.CB2_BATTLE and now != screen) or now == Addr.CB2_OVERWORLD or now in Addr.CB2_MAP_LOAD_SET:
            return False
        self.mgba.hold(button, 20)
        return True

    # ── a double battle: two of ours choose, one after the other ─────────────────────
    def _our(self) -> int:
        """The battler of ours the game is dealing with: 0, or in a double battle 0 / 2 (reader.our_battler)."""
        return sides(getattr(self, "reader", None))[0]

    def _double(self) -> bool:
        return getattr(getattr(self, "reader", None), "is_double_battle", lambda: False)()

    def _menu_ctrl(self) -> int:
        """gBattlerControllerFuncs of that battler: which menu it is at."""
        from game.constants import Addr
        return self.mgba.read32(Addr.BATTLE_CTRL_FUNC + 4 * self._our())

    def _field(self) -> dict[int, tuple[int, str, int, int]]:
        """{battler: (personality, name, HP, max HP)} of everybody standing in a double battle (0 / 2 ours, 1 / 3 the foe's)."""
        from game.constants import SPECIES_NAMES
        out = {}
        for b in range(4):
            mon = self.reader.read_battler(b)
            if mon and self.reader.battler_hp(b):
                out[b] = (mon["personality"], SPECIES_NAMES.get(mon["species"], "?"), mon["hp"], mon["max_hp"])
        return out

    def _double_turn_line(self) -> str:
        """Whose choice it is, for the model."""
        field, b = self._field(), self._our()
        me = field.get(b, (0, "your Pokémon", 0, 0))[1]
        foes = ", ".join(f"{n} {hp}/{mx}" for i, (_p, n, hp, mx) in sorted(field.items()) if i & 1)
        return (f"Two-on-two battle — now choose for {me}" + (f" ({field[2][1]}, beside it, chooses after that)" if b == 0 and 2 in field else "")
                + (f". Foes: {foes}" if foes else "") + ". Call use_move / switch_pokemon / use_item.")

    def _double_summary(self) -> str:
        """Play the turn of a double battle on to the next choice (or the end) and say what became of the four."""
        from game.state import GameContext
        before = self._field()
        after = self._battle_settle()
        fainted = {p.personality for p in [*self.reader.read_party(), *self.reader.read_enemy_party()] if p.current_hp == 0}
        bits = [f"{'foe' if b & 1 else 'your'} {name} fainted" for b, (pid, name, _hp, _mx) in sorted(before.items(), key=lambda kv: (not kv[0] & 1, kv[0])) if pid in fainted]
        if self.reader.detect_context() == GameContext.IN_BATTLE:
            bits += [f"{'foe' if b & 1 else 'your'} {name} {hp}/{mx}" for b, (_p, name, hp, mx) in sorted(self._field().items(), key=lambda kv: (not kv[0] & 1, kv[0]))]
        return (f" [{'; '.join(bits)}]" if bits else "") + f" {after}"

    def _double_chosen(self, what: str, note: str, battler: int) -> str:
        """`what` has just been chosen for `battler` in a double battle. If the partner chooses next, hand that choice over; else the turn plays: report it.
        `note` is the event stream's name for a move ('' for a switch). A target question gets the game's own default (the left-hand foe while it stands)."""
        from agent import events
        from game.constants import Addr
        from game.menu import forced_party_screen
        from game.state import GameContext
        name = self._field().get(battler, (0, "your Pokémon", 0, 0))[1]
        for _ in range(30):
            self._wait_idle()
            self.mgba.tick(10)
            if self.reader.detect_context() != GameContext.IN_BATTLE and (forced_party_screen(self.mgba, self.reader) or self._battle_truly_over()):
                break
            if self.mgba.read32(Addr.BATTLE_MAIN_FUNC) != Addr.BATTLE_MAIN_ACTION_SELECT:
                break                                        # both have chosen: the turn is playing
            if battler == 0 and self.reader.battler_choosing(2):
                if note:
                    events.note_move(note)
                return f"{what} for {name}; the turn plays once both have chosen. {self._double_turn_line()}"
            self.mgba.hold("A", 20)
        else:
            return f"{what} for {name}, but the battle menu did not respond as expected — call advance_dialog."
        return (f"Used {note} with {name}." if note else f"{what} for {name}.") + self._double_summary()

    def _active_moves_view(self):
        """(move_ids, names, pp, disabled_slot, disabled_turns) for the ACTIVE battler, with a
        Disabled move's PP zeroed (so ranking/validation skip it). Tolerates readers that predate
        the Disable fields."""
        ids, names, pp = self.reader.read_active_battle_moves()
        dmove, turns = self.reader.read_disabled_move(self._our())
        slot = ids.index(dmove) if dmove and dmove in ids else None
        eff = list(pp)
        if slot is not None:
            eff[slot] = 0
        return ids, names, eff, slot, turns

    def _battle_truly_over(self) -> bool:
        """Distinguish a real battle end from a transient non-IN_BATTLE state — a Gym
        Leader's fainted Pokémon being replaced by its next one briefly reads as a
        menu/transition. gBattleOutcome is 0 all through a battle (including send-outs)
        and non-zero only at the true end; OVERWORLD also means it's over. (Without
        this, use_move declared victory after only Brock's Geodude, so the agent left
        the gym at 0 badges and got stuck at the Pewter guard.)"""
        from game.constants import Addr
        from game.state import GameContext
        if self.reader.detect_context() == GameContext.OVERWORLD:
            return True
        return self.mgba.read8(Addr.BATTLE_OUTCOME) != 0

    def _battle_ended_first(self, instead_of: str) -> str:
        """'' while the battle is on. Else the answer to an action that came too late: a move that goes on by itself (Rollout) can win the battle while the menu is being opened,
        and the call then blamed the menu ("Couldn't select Raichu") — after pressing its way across the field."""
        from agent.events import battle_outcome_label
        from game.constants import Addr
        if not self._battle_truly_over():
            return ""
        how = battle_outcome_label(self.mgba.read8(Addr.BATTLE_OUTCOME))
        return f"{instead_of}: the battle ended first ({how}). {self._after_battle() or 'You are back on the field.'}"

    def _use_move(self, name: str, guard: bool = False) -> str:
        """Use a move (see _use_move_inner), then let the event stream notice what the turn did (a KO, a level-up,
        a faint, the battle ending) — grind/go_to play hundreds of these inside one tool call."""
        from agent import events
        events.observe(getattr(self, "reader", None))       # sees the battle START even if this move ends it
        out = ""
        try:
            out = self._use_move_inner(name, guard)
            return out
        finally:
            m = re.match(r"Used ([^.\[(,]+)", str(out))
            if m:
                events.note_move(m.group(1).strip())
            events.observe(getattr(self, "reader", None))

    def _use_move_inner(self, name: str, guard: bool = False) -> str:
        """Use a move by name in battle, deterministically.

        Per pokefirered HandleInputChooseMove, pressing A commits
        gMoveSelectionCursor[gActiveBattler] as the chosen move. So we: advance to
        the FIGHT move menu (detected by gBattlerControllerFuncs[0] ==
        CTRL_CHOOSE_MOVE), WRITE the target slot into the cursor, press A to
        commit, then let the turn RESOLVE (the move executes and PP decrements only
        after both sides have chosen and the turn plays out — checking sooner is
        why this looked broken before). Success = that move's PP dropped (or the
        battle ended). In a double battle the move is for the one of ours that is choosing (_our), and
        the call ends when the other one's choice is up (_double_chosen)."""
        from game.constants import Addr
        from game.state import GameContext
        from game.menu import _healthy_roster, forced_party_screen
        from knowledge.leafgreen_data import MOVE_POWER, SUICIDE_MOVES
        if forced_party_screen(self.mgba, self.reader):
            return (f"Your Pokémon fainted — the game is forcing a replacement. Call "
                    f"switch_pokemon('<name or slot>') first. Healthy: {_healthy_roster(self.reader)}.")
        if self._double() and self.reader.detect_context() == GameContext.IN_BATTLE and not self.reader.battler_choosing(self._our()):
            said = self._battle_settle()                     # a turn is still playing: whose move this would be is only known at the next choice
            if self.reader.detect_context() != GameContext.IN_BATTLE or not self.reader.battler_choosing(self._our()):
                return said
        party = self.reader.read_party()
        if not party:
            return "No active Pokémon."
        if self.nuzlocke and self.reader.detect_context() == GameContext.IN_BATTLE:        # only reachable if something revived it (a healing spot on the way)
            at = active_slot(self.reader, party)
            if at is not None and self._nuzlocke_dead(party[at]) and any(q.current_hp > 0 and not self._nuzlocke_dead(q) for q in party):
                return f"NUZLOCKE: {party[at].nickname or party[at].species_name} died — it cannot fight. switch_pokemon to someone else."
        # Validate + index against the ACTIVE battler's moves (gBattleMons[0]) — the set
        # the FIGHT menu shows and MOVE_CURSOR indexes. Using the lead (party[0]) here is
        # wrong once another mon is out (switch / forced send-out after a faint): its slot
        # order differs, so the cursor could land on an EMPTY slot (a caught Pidgey with
        # two moves). Out of battle, fall back to the lead so name errors still read sanely.
        in_battle = self.reader.detect_context() == GameContext.IN_BATTLE
        dslot, dturns = None, 0
        if in_battle:
            _ids, move_names, pp, dslot, dturns = self._active_moves_view()
            # During the battle intro / a send-out animation gBattleMons[0] can still be
            # unpopulated (all blank) even though cb2 already says IN_BATTLE; that made a
            # perfectly valid move read as "not a known move". Give it a moment to fill.
            for _ in range(10):
                if any(move_names):
                    break
                self.mgba.tick(30)
                _ids, move_names, pp, dslot, dturns = self._active_moves_view()
            # Or STALE: until the intro has sent ours out it holds the LAST battle's moves (a travel hand-off returns that early), and refusing on those
            # presses nothing, so the battle never moved. A name that isn't there gets the intro pressed through and one more look.
            wanted = name.lower().strip()
            choosing = (Addr.CTRL_CHOOSE_ACTION, Addr.CTRL_CHOOSE_ACTION_ALT, Addr.CTRL_CHOOSE_MOVE)        # already at a choice: the battler is current, press nothing
            unknown = wanted != "struggle" and wanted not in [m.lower() for m in move_names]
            unread = guard and not self.mgba.read32(Addr.BATTLE_TYPE_FLAGS) & Addr.BATTLE_TYPE_TRAINER      # the catch guard judges this battle's numbers
            if (unknown or unread) and self._menu_ctrl() not in choosing:
                self._advance_dialog()
                _ids, move_names, pp, dslot, dturns = self._active_moves_view()
        else:
            move_names, pp = party[0].move_names, party[0].pp
        names = [n.lower() for n in move_names]
        key = name.lower().strip()
        usable = [m for m, q in zip(move_names, pp) if m and q > 0]
        if in_battle and (key == "struggle" or not usable):
            # Every move is out of PP (or Disabled): the game ignores the move menu and uses
            # Struggle by itself on FIGHT. There is no "Struggle" slot to select — the old reply
            # was "'Struggle' is not a known move", which stranded the model for 30+ calls.
            if usable:
                return (f"Struggle is only forced when EVERY move is out of PP/Disabled; you can still "
                        f"use: {', '.join(usable)}.")
            return self._struggle()
        if not key or key not in names:   # `not key` guards an empty name matching an empty slot
            return (f"'{name}' is not a known move for {self._on_field_label(party)} right now (a move may have been replaced when it learned a new one). "
                    f"Its moves: {self._moves_with_pp(move_names, pp)}.{self._who_knows(party, key)}")
        slot = names.index(key)
        move_label = move_names[slot]
        if slot == dslot:
            alt = ", ".join(m for m, q in zip(move_names, pp) if m and q > 0)
            return (f"{move_label} is DISABLED ({dturns} more turn(s)) — the game refuses it, so "
                    f"pressing it again does nothing. Use a different move: {alt or 'none left'}.")
        if pp[slot] == 0:
            left = [(m, q) for m, q in zip(move_names, pp) if m and q > 0]
            if not left:
                return f"{move_label} has no PP left, and neither does any other move — Struggle is all that's left: switch_pokemon to a Pokémon with PP, or heal() once the battle is over."
            return f"{move_label} has no PP left — usable now: {self._moves_with_pp(*zip(*left))}."
        if in_battle and move_label in SUICIDE_MOVES:
            others = [m for i, (m, q) in enumerate(zip(move_names, pp))
                      if m and q > 0 and i != slot and i != dslot and m not in SUICIDE_MOVES
                      and MOVE_POWER.get(m, 0) > 0]
            if others:
                return (f"Refused: {move_label} faints your own Pokémon (no XP, and it has to be revived). "
                        f"Attack with {', '.join(others)} instead.")
        if in_battle and guard and (refused_msg := self._catch_guard(move_label, move_names, pp)):
            return refused_msg                                   # the model's own call only: the autopilot never fights a catch target
        # Remember who's giving the order so we can tell if it fainted mid-turn (#68):
        # a faster foe can KO our lead before our move executes, in which case PP never
        # drops and the naive success check would mash A blindly through the forced
        # send-out prompt. 0 means Tier-2 decryption gave us nothing usable — don't
        # arm the identity guard on it (only the HP==0 faint signal is trustworthy then).
        was_out = self._who_is_out() if in_battle else (0, 0)
        self._own_switch = False

        # A prior level-up may have left a move-learn prompt pending — resolve it
        # before attacking (else committing a move would mash it into an overwrite).
        learn = self._maybe_drive_learn()
        if learn:
            return learn

        forced_msg = ("Your Pokémon fainted — the game is forcing a replacement. Call "
                      "switch_pokemon('<name or slot>'). Healthy: {}.")
        battler = self._our()
        refused = 0
        commits = 0                         # times we pressed A on the move menu for this call (a landed move ends the call, so >3 means it is being refused)
        for _ in range(60):                 # the rival's first fight plays Oak's battle tutorial (~35 text boxes) before the action menu: 20 was not enough
            if forced_party_screen(self.mgba, self.reader):
                return forced_msg.format(_healthy_roster(self.reader))
            if self.reader.detect_context() != GameContext.IN_BATTLE:
                if self._battle_truly_over():
                    return self._after_battle() or "Battle is over."
                # Transient (a fainted foe being replaced by the Leader's next
                # Pokémon reads as a brief menu/transition) — advance, don't bail.
                self._battle_advance()
                continue
            self._wait_idle()
            if self._menu_ctrl() != Addr.CTRL_CHOOSE_MOVE:
                # A level-up delete box (offered move pending) hides behind the same
                # "advance text" path — resolve it instead of pressing A through it.
                learn = self._maybe_drive_learn()
                if learn:
                    return learn
                self._battle_advance()    # advance intro/result text, or open FIGHT
                continue
            if self._other_is_out(was_out, move_label):      # the slot was looked up in ANOTHER Pokémon's moves: pressing it here would use whatever sits in that place
                return self._swapped_out(move_label, slot, was_out)
            # Move menu is up: pick the slot and commit. PP is read from the ACTIVE
            # battler (gBattleMons[0]) — the live in-battle PP that decrements when the
            # move lands, and matches the slot the cursor indexes.
            pp_before = self.reader.read_active_battle_moves()[2][slot]
            # The menu is up, so any Disable the foe used during the previous turn's text has landed — the pre-flight check above can have run before it did (a watched run: use_move
            # re-committed a freshly Disabled move through 60 text-advance rounds, 2.5 min of game time, until the watchdog fired). Look again before committing.
            _i, _n, _pp, dslot_now, dturns_now = self._active_moves_view()
            if dslot_now == slot:
                self._battle_press("B")              # clear the "is disabled!" box / back out to the action menu
                alt = ", ".join(m for m, q in zip(move_names, _pp) if m and q > 0 and m != move_label)
                return (f"{move_label} is DISABLED ({dturns_now} more turn(s)) — the game refuses it, so "
                        f"pressing it again does nothing. Use a different move: {alt or 'none left'}.")
            commits += 1
            if commits > 3:                           # committed the same move three times and its PP never dropped: the game is refusing it, whatever the reason
                self._battle_press("B")
                alt = ", ".join(m for m, q in zip(move_names, pp) if m and q > 0 and m != move_label)
                return (f"{move_label} keeps not going through — the game is refusing it (Disabled, Taunted…) or your Pokémon can't move (asleep, paralysed, flinching). "
                        f"Read the observation for its status; try a different move: {alt or 'none'}, or switch_pokemon.")
            from agent import events
            events.observe(self.reader)          # the move menu is up: the foe reads cleanly now (battle start)
            foe_before = self._foe_mark()
            self.mgba.write8(Addr.MOVE_CURSOR + self._our(), slot)
            self.mgba.hold("A", 20)       # A edge → commits gMoveSelectionCursor
            # A committed move leaves the move menu at once. If it is STILL up after settling,
            # the game refused the choice (Disabled, Taunted, Torment, ...): never loop on it.
            self._wait_idle()
            self.mgba.tick(20)
            if (self._menu_ctrl() == Addr.CTRL_CHOOSE_MOVE
                    and self.reader.read_active_battle_moves()[2][slot] == pp_before):
                refused += 1
                if refused >= 2:
                    self._battle_press("B")          # back out to the action menu
                    alt = ", ".join(m for m, q in zip(move_names, pp) if m and q > 0 and m != move_label)
                    return (f"The game refused {move_label} (it is disabled or otherwise blocked) — it "
                            f"will not work this turn. Use a different move: {alt or 'none'}.")
                if self._double():
                    continue
            if self._double():
                return self._double_chosen(f"{move_label} is chosen", move_label, battler)
            # Let the turn resolve — advance result text until OUR move's PP drops,
            # the battle truly ends, or the next action menu appears.
            for _ in range(24):
                if forced_party_screen(self.mgba, self.reader):
                    return (f"Used {move_label}, but your Pokémon fainted — " +
                            forced_msg.format(_healthy_roster(self.reader)))
                if self.reader.read_active_battle_hp() and self._other_is_out(was_out, move_label):       # (before the PP look: these would be the other one's)
                    return self._swapped_out(move_label, slot, was_out, pp_before)
                if self.reader.read_active_battle_moves()[2][slot] < pp_before:
                    summary = self._turn_summary()             # (plays the turn out: the foe's HP is final after it)
                    if self.reader.detect_context() == GameContext.IN_BATTLE and self.reader.read_active_battle_hp() and self._other_is_out(was_out, move_label):
                        return self._swapped_out(move_label, slot, was_out, pp_before)
                    return f"Used {move_label}.{self._no_effect_note(move_label, foe_before)}{summary}{self._status_streak_note(move_label)}"
                # A KO can trigger a level-up move-learn while we're still advancing
                # result text — catch it (offered set ~16 frames before the box) and
                # resolve per policy rather than mashing A into an overwrite.
                learn = self._maybe_drive_learn()
                if learn:
                    return f"Used {move_label}. {learn}. {self._battle_settle()}"      # played on: stopping here reported the fainted foe
                if self.reader.detect_context() != GameContext.IN_BATTLE and self._battle_truly_over():
                    return f"Used {move_label} (battle ended). {self._after_battle()}".rstrip()
                # The active mon fainted (or was swapped out) before the move resolved — its
                # PP never dropped, so we'd otherwise mash A through the forced send-out and
                # confirm a switch blind (#68). Stop and hand the model a truthful obs so it
                # can pick who to send out next (switch_pokemon), rather than a misleading
                # "Could not use…". Read the ACTIVE battler (gBattleMons[0]), not the lead.
                if self.reader.read_active_battle_hp() == 0:
                    return (f"Your lead fainted before {move_label} could resolve — "
                            f"the foe was faster. Send out your next Pokémon with "
                            f"switch_pokemon.")
                self._wait_idle()
                self.mgba.hold("A", 18)
        if forced_party_screen(self.mgba, self.reader):
            return forced_msg.format(_healthy_roster(self.reader))
        return f"Could not use {name} — the battle menu did not respond as expected."

    def _who_is_out(self) -> tuple[int, int]:
        """(species, personality) of our battler: one value to see whether the same Pokémon is still out."""
        return self.reader.read_active_battle_species(), getattr(self.reader, "read_active_battle_personality", lambda: 0)()

    def _other_is_out(self, was: tuple[int, int], move_label: str) -> bool:
        """Another Pokémon stands there than `was` (_who_is_out before the move), not by our own Baton Pass or free switch. A species that changed under our own Transform is still the same Pokémon."""
        from game.constants import Addr
        species, personality = self._who_is_out()
        if move_label == "Baton Pass" or self._own_switch or not was[0] or (species, personality) == was:
            return False
        turned = self.mgba.read32(Addr.BATTLE_MON0_SPECIES + Addr.BATTLE_MON_SIZE * self._our() + Addr.BATTLE_MON_STATUS2) & Addr.STATUS2_TRANSFORMED
        return personality != was[1] or not turned

    def _swapped_out(self, move_label: str, slot: int, was: tuple[int, int], pp_before: int | None = None) -> str:
        """Another Pokémon of ours is out than the one the move was meant for, and no replacement was asked for: the foe's Whirlwind / Roar dragged it in.
        `pp_before`: the move had been committed (its PP then); None = it was never pressed."""
        from game.constants import SPECIES_NAMES
        after = self._battle_settle()
        party = self.reader.read_party()
        old = next((p for p in party if p.species_id == was[0] and was[1] in (0, p.personality)), None) or next((p for p in party if was[1] and p.personality == was[1]), None)     # (it had transformed)
        name, now = SPECIES_NAMES.get(old.species_id if old is not None else was[0], "Your Pokémon"), SPECIES_NAMES.get(self.reader.read_active_battle_species(), "another Pokémon")
        if old is not None and old.current_hp == 0:
            return f"{name} fainted before {move_label} could resolve; {now} is out now. {after}"
        used = pp_before is not None and old is not None and slot < len(old.pp) and old.pp[slot] < pp_before
        return ((f"Used {move_label}. Then the foe" if used else f"{move_label} was NOT used: the foe") + f" sent {name} back to your team (Whirlwind / Roar do that) and dragged {now} out. "
                f"Nobody fainted; pick one of {now}'s moves, or switch_pokemon. {after}")

    def _foe_mark(self) -> tuple | None:
        """(which Pokémon the foe is, its HP): taken before a move and again after the turn to see whether the move did anything. None when it cannot be read, or in a
        double battle (the move may have gone to the other foe)."""
        from game.constants import Addr
        try:
            foe = self.reader.read_enemy_lead()
            if not foe or not foe.max_hp or self.mgba.read32(Addr.BATTLE_TYPE_FLAGS) & Addr.BATTLE_TYPE_DOUBLE:
                return None
            return (foe.species_id, foe.level, foe.max_hp), foe.current_hp
        except Exception:
            log_once("battle._foe_mark", "battle._foe_mark: tolerated failure (a miss will not be reported)")
            return None

    def _no_effect_note(self, move_label: str, before: tuple | None) -> str:
        """' It did NO damage: …' when the attack was used (its PP is spent) and the same foe's HP is what it was, else ''. Moves that do not hit on the turn they are used are left out."""
        from game.state import GameContext
        from knowledge.battle import effectiveness_vs, no_damage_note, sure_hit_line
        from knowledge.leafgreen_data import MOVE_POWER, MOVE_TYPE
        from knowledge.move_semantics import ability_blocks, kind_of, net_accuracy
        kind = kind_of(move_label)
        if before is None or MOVE_POWER.get(move_label, 0) <= 0 or kind in ("charge", "semi_inv", "future", "reactive") or (kind == "false_swipe" and before[1] <= 1):
            return ""
        try:
            after = self._foe_mark()
            if self.reader.detect_context() == GameContext.OVERWORLD or after != before or not after[1]:       # (the replacement screen after OUR faint is a menu: a miss still counts)
                return ""
            foe = self.reader.read_enemy_lead()
            ability, types = self.reader.read_foe_battler().get("ability", 0), self._battle_types()[1]
            mt = MOVE_TYPE.get(move_label)
            immune = kind != "hidden_power" and bool(mt) and (bool(ability_blocks(mt, ability)) or bool(types) and effectiveness_vs(mt, types) == 0)
            stage = net_accuracy(*(self.reader.read_stat_stages(b) for b in sides(self.reader)))
            party = self.reader.read_party()
            _ids, names, pp, _d, _t = self._active_moves_view()
            if not self.reader.read_active_battle_hp():
                names = []                                    # ours fainted this turn: only the teammates' moves are of use
            return no_damage_note(move_label, foe.species_name or "the foe", stage, immune, sure_hit_line(names, pp, party, active_slot(self.reader, party), types, ability))
        except Exception:
            log_once("battle._no_effect_note", "battle._no_effect_note: tolerated failure (continuing without it)")
            return ""

    @staticmethod
    def _moves_with_pp(move_names, pp) -> str:
        """'Sleep Powder (PP 15), Vine Whip (PP 0)' — the moves a Pokémon has, with the PP each has left."""
        return ", ".join(f"{m} (PP {q})" for m, q in zip(move_names, pp) if m) or "none"

    def _status_streak_note(self, move_label: str) -> str:
        """Warn when the same no-damage move is used turn after turn (Growl/Harden spam)."""
        from knowledge.leafgreen_data import MOVE_POWER
        if MOVE_POWER.get(move_label, 0) > 0:
            self._status_streak = (None, 0)
            return ""
        last, n = self._status_streak
        n = n + 1 if last == move_label else 1
        self._status_streak = (move_label, n)
        if n >= 2:
            return (f" ⚠ {move_label} deals no damage and this is {n}× in a row — it will never win the "
                    "fight. Attack with a damaging move, switch_pokemon, or flee_battle().")
        return ""

    def _struggle(self) -> str:
        """All moves are out of PP / Disabled: FIGHT -> the game auto-uses Struggle. Press A at the
        action menu (cursor on FIGHT) and let the turn play out; confirm by either side's HP moving
        or the battle ending. Struggle's recoil hurts, so the caller should heal() afterwards."""
        from game.constants import Addr
        from game.state import GameContext
        from game.menu import _healthy_roster, forced_party_screen
        if self._double():
            battler = self._our()
            self._battle_advance()                       # FIGHT: with nothing usable the game picks Struggle itself
            return self._double_chosen("Struggle is chosen", "Struggle", battler)
        foe0 = self.reader.read_enemy_lead()
        foe_hp0 = foe0.current_hp if foe0 else None
        my_hp0 = self.reader.read_active_battle_hp()
        for _ in range(30):
            if forced_party_screen(self.mgba, self.reader):
                return ("Used Struggle, but your Pokémon fainted — the game is forcing a replacement. "
                        f"Call switch_pokemon('<name or slot>'). Healthy: {_healthy_roster(self.reader)}.")
            if self.reader.detect_context() != GameContext.IN_BATTLE:
                if self._battle_truly_over():
                    return f"Used Struggle (battle ended). {self._after_battle()}".rstrip()
                self._battle_advance()
                continue
            if self._menu_ctrl() == Addr.CTRL_CHOOSE_MOVE:
                self._battle_press("B")              # never sit in the move menu
                continue
            foe = self.reader.read_enemy_lead()
            if (foe and foe_hp0 is not None and foe.current_hp != foe_hp0) \
                    or self.reader.read_active_battle_hp() != my_hp0:
                return (f"Used Struggle (no PP / Disabled moves).{self._turn_summary()} "
                        "Heal at a Pokémon Center soon — it restores PP.")
            self._battle_advance()
        return "Struggle did not resolve — call advance_dialog, then use_move again."

    def _no_attack_turn(self) -> str:
        """The active Pokémon has no damaging move that can hurt the foe (attacks out of PP / Disabled /
        immune, or it only knows status moves like Harden). Spamming a status move never ends the fight
        (the 2026-11-13 zero-PP loop), so in order: no PP at all -> Struggle; a teammate that can still
        attack -> switch to it; a wild battle -> run; last resort (trainer, nobody left) -> whatever
        move has PP, preferring a damaging one."""
        from game.constants import Addr
        from knowledge.leafgreen_data import MOVE_POWER
        from knowledge.party import can_attack
        _ids, names, pp, _d, _t = self._active_moves_view()
        if not any(n and q > 0 for n, q in zip(names, pp)):
            return self._struggle()
        party = self.reader.read_party()
        active = active_slot(self.reader, party)
        cands = [(q.level, i) for i, q in enumerate(party)
                 if i != active and q.max_hp and q.current_hp / q.max_hp >= 0.3
                 and can_attack(q)]
        if cands:
            return self._switch_pokemon(str(max(cands)[1] + 1))
        if not (self.mgba.read32(Addr.BATTLE_TYPE_FLAGS) & Addr.BATTLE_TYPE_TRAINER):
            return self._flee_battle()
        usable = [(MOVE_POWER.get(n, 0), n) for n, q in zip(names, pp) if n and q > 0]
        return self._use_move(max(usable)[1])

    def _battle_trapped(self) -> bool:
        """Is the ACTIVE battler held (Wrap/Bind/Fire Spin/Clamp/Whirlpool for 2-5 turns, or Mean Look / Spider
        Web / Block until it leaves)? Then neither Run nor a voluntary switch is allowed."""
        try:
            return bool(self.reader.is_trapped(0))
        except Exception:
            log_once("battle._battle_trapped", "battle._battle_trapped: tolerated failure (continuing with a default)")
            return False

    def _escape_blocker(self) -> str:
        """'' when Run can work, else why not: the foe's Shadow Tag / Arena Trap / Magnet Pull (knowledge.run_away). Run into one failed every
        turn, and the answer "try again" kept the model (and go_to's own flee) pressing it for ever."""
        from game.constants import Addr
        from knowledge.run_away import escape_refusal, trapping_ability
        try:
            me, foe = (self.reader.read_battler(b) for b in sides(self.reader))
            if not foe or not me:
                return ""
            mine, _theirs = self._battle_types()
            ability = trapping_ability(foe["ability"], me["ability"], mine, self.mgba.read16(Addr.BATTLE_MON0_SPECIES + Addr.BATTLE_MON_SIZE * self._our() + 0x2E))
            if not ability:
                return ""
            en = self.reader.read_enemy_lead()
            return escape_refusal(ability, (en.species_name if en and en.species_id else "the foe") or "the foe")
        except Exception:
            log_once("battle._escape_blocker", "battle._escape_blocker: tolerated failure (running as before)")
            return ""

    def _switch_blocker(self) -> str:
        """'' when the game allows a voluntary switch, else why not: the foe's Shadow Tag / Arena Trap / Magnet Pull (knowledge.run_away.holding_ability)."""
        from game.constants import Addr
        from knowledge.run_away import holding_ability, switch_refusal

        def held() -> str:
            me, foe = (self.reader.read_battler(b) for b in sides(self.reader))
            return holding_ability(foe["ability"], me["ability"], self._battle_types()[0]) if foe and me else ""
        try:
            if held() and self.mgba.read32(Addr.BATTLE_MAIN_FUNC) != Addr.BATTLE_MAIN_ACTION_SELECT:
                self._advance_dialog()          # text is still playing: the foe may be the LAST battle's, or on its way out — judge at the menu
            ability = held()
            en = self.reader.read_enemy_lead()
            return switch_refusal(ability, (en.species_name if en and en.species_id else "") or "the foe") if ability else ""
        except Exception:
            log_once("battle._switch_blocker", "battle._switch_blocker: tolerated failure (trying the switch)")
            return ""

    def _trapped_message(self, what: str) -> str:
        v = {}
        try:
            v = self.reader.read_battle_volatiles(self._our())
        except Exception:
            log_once("battle._trapped_message", "battle._trapped_message: tolerated failure (continuing with a default)")
            pass
        why = ("a trapping move (Wrap/Bind/Fire Spin/Clamp/Whirlpool — it wears off after 2-5 turns)"
               if v.get("wrapped") else "Mean Look / Spider Web / Block (it holds you until the foe is gone)")
        return (f"You can't {what} — you're trapped by {why}. Keep attacking (or heal with an item); the game "
                "will refuse Run and voluntary switches until it ends. Once it does, flee/switch normally.")

    def _flee_battle(self) -> str:
        """Run from a WILD battle. Drives the action menu to RUN (writes the action
        cursor, like use_move does for the move cursor) and confirms escape by the
        battle ending. Trainer battles can't be fled. The escape roll can fail (the
        foe is faster) — this retries across turns, and reports if it can't get
        away so the caller can fight instead."""
        from game.state import GameContext
        from game.constants import Addr
        if self.reader.detect_context() != GameContext.IN_BATTLE:
            return "Not in a battle — nothing to flee."
        if self.mgba.read32(Addr.BATTLE_TYPE_FLAGS) & Addr.BATTLE_TYPE_TRAINER:
            return "Can't run from a trainer battle — win it or switch Pokémon."
        if not self.mgba.read32(Addr.BATTLE_TYPE_FLAGS) & Addr.BATTLE_TYPE_SAFARI and self._battle_trapped():
            return self._trapped_message("run")
        if not self.mgba.read32(Addr.BATTLE_TYPE_FLAGS) & Addr.BATTLE_TYPE_SAFARI and self._menu_ctrl() not in (
                Addr.CTRL_CHOOSE_ACTION, Addr.CTRL_CHOOSE_ACTION_ALT, Addr.CTRL_CHOOSE_MOVE):
            self._advance_dialog()           # the intro is still up: the foe's species reads as garbage, so a legendary would pass for an ordinary Pokémon and be run from
        held = None if self.mgba.read32(Addr.BATTLE_TYPE_FLAGS) & Addr.BATTLE_TYPE_SAFARI else self._escape_blocker()
        if held:
            return held
        if self._catch_kind() == "one_shot" and not self.nuzlocke:       # a legendary that is run from is gone for good; losing to it leaves it there
            from knowledge.one_shot import DOORSTEP_SLOT, MAX_LEGEND_TRIES, SAVE_SLOT
            foe = self.reader.read_enemy_lead()
            balls, key = self._ball_count(), (foe.personality, "flee")
            tries = self._legend_map_tries()
            can_retry = tries < MAX_LEGEND_TRIES and any(getattr(self.mgba, "saved_this_session", lambda s: False)(s) for s in (SAVE_SLOT, DOORSTEP_SLOT))
            if balls or can_retry or self._guard_warned != key:
                self._guard_warned = key
                return (f"Not fleeing: {foe.species_name} appears once and running loses it for good (losing the battle leaves it there). "
                        + (f"Catch it: catch() ({balls} balls left)." if balls else
                           (f"You are out of balls, but the fight can be redone: load_state({SAVE_SLOT}) goes back to its start and load_state({DOORSTEP_SLOT}) to the walk-up; both put your "
                            f"balls back (try {tries + 1} of {MAX_LEGEND_TRIES}). Put it to sleep first this time — it doubles the odds of every ball."
                            if can_retry else "You have no balls and no tries left: call flee_battle() again if you mean to give it up.")))
        shiny = self._wild_shiny()
        if shiny and self._ball_count() > 0:
            return (f"Not fleeing: that is a SHINY {shiny.species_name} (1 in 8192). Weaken it gently (see the ONE-SHOT/SHINY block), "
                    "put it to sleep or paralyse it, then catch(). load_state(9) retries if it faints.")
        for _ in range(30):
            if self.reader.detect_context() != GameContext.IN_BATTLE:
                if left := self._left_battle_screen():
                    return left
                self.mgba.tick(15)                                      # a fade (the replacement screen coming up): press nothing into it
                continue
            self._wait_idle()
            if self.reader.detect_context() != GameContext.IN_BATTLE:
                continue                                                # the wait ran on into the field (escaped) or the forced party screen (fainted): the top of the loop says which
            ctrl = self._menu_ctrl()
            if ctrl in (Addr.CTRL_CHOOSE_ACTION, Addr.CTRL_CHOOSE_ACTION_ALT, *Addr.SAFARI_MENU):
                self.mgba.write8(Addr.ACTION_CURSOR + self._our(), Addr.ACTION_RUN)   # select RUN
                self.mgba.hold("A", 20)                                 # commit
            elif ctrl == Addr.CTRL_CHOOSE_MOVE:
                # The FIGHT move menu is up (a zero-PP move was picked: "There's no PP left for this move!"
                # — the 2026-11-21 chain's 2,466-call loop). A would re-pick a move; B backs out to the action menu.
                self._battle_press("B")
            else:
                self._battle_press("A")   # advance intro / result / escape text
        if self.reader.detect_context() != GameContext.IN_BATTLE and (left := self._left_battle_screen()):
            return left
        return ("Couldn't get away (the escape failed or the foe is faster) — "
                "try flee_battle again, or use_move to fight.")

    def _left_battle_screen(self) -> str:
        """What it means that the battle screen is gone during an escape ('' = nothing yet, a fade). Not always "got away": when the escape roll fails the foe attacks, and the
        party screen that a faint forces open is off the battle screen too (flee_battle called that a clean escape, and travel walked on into the open screen)."""
        from game.constants import Addr
        from game.menu import _healthy_roster, forced_party_screen
        from game.state import GameContext
        if forced_party_screen(self.mgba, self.reader):
            return (f"{self.FLEE_FAINTED} — the game is forcing a replacement. Call switch_pokemon('<name or slot>'), then flee_battle again or fight. "
                    f"Healthy: {_healthy_roster(self.reader)}.")
        outcome = self.mgba.read8(Addr.BATTLE_OUTCOME)
        if outcome in (Addr.B_OUTCOME_LOST, Addr.B_OUTCOME_DREW):
            self._advance_to_control(tries=30)                          # the blackout text, back to a Pokémon Center
            return f"{self.FLEE_FAINTED}, and it was your last one: you blacked out and are back where you last healed, with the party restored."
        if outcome or self.reader.detect_context() == GameContext.OVERWORLD:
            for _ in range(40):                                         # back to the field without a press: there is no text left to close
                if self.reader.detect_context() != GameContext.TRANSITIONING:
                    break
                self.mgba.tick(8)
            return "Got away safely — fled the wild battle."
        return ""

    FLEE_FAINTED = "You did NOT escape: the escape failed and your Pokémon fainted"

    # ── Catching ──────────────────────────────────────────────────────────────
    def _catch_kind(self) -> str:
        """Why the wild foe must not be knocked out or run from ('' = it may be): knowledge.catch_guard.target_kind."""
        from game.constants import Addr
        from knowledge.catch_guard import target_kind
        try:
            flags = self.mgba.read32(Addr.BATTLE_TYPE_FLAGS)
            if flags & (Addr.BATTLE_TYPE_TRAINER | Addr.BATTLE_TYPE_SAFARI):
                return ""
            foe = self.reader.read_enemy_lead()
            if not foe or foe.current_hp <= 0:
                return ""
            species, _name = true_species(foe)
            return target_kind(species, self.reader.read_current_map(), shiny=bool(self._wild_shiny()), roamer=self._wild_roamer(),
                               owned=self.reader.read_dex_owned(species), thrown=bool(foe.personality) and foe.personality == self._ball_thrown_at,
                               balls=self._ball_count())
        except Exception:
            log_once("battle._catch_kind", "battle._catch_kind: tolerated failure (no guard this turn)")
            return ""

    def _catch_guard(self, move: str, move_names, pp) -> str:
        """'' when `move` is fine to use, else why not: it could faint a Pokémon that is being caught. With no balls left
        it warns once and lets a repeat through (nothing could catch it then, and a refusal would only loop)."""
        from knowledge.catch_guard import loses_target, refusal, split_moves
        from knowledge.mon_quality import hidden_power
        kind = self._catch_kind()
        if not kind:
            return ""
        user, foe = (self.reader.read_battler(b) for b in sides(self.reader))
        lead = self.reader.read_enemy_lead()
        if not user or not foe or not lead:
            return ""
        user["types"], foe["types"] = self._battle_types()
        user["hp_frac"] = user["hp"] / user["max_hp"] if user["max_hp"] else 1.0
        party = self.reader.read_party()
        at = active_slot(self.reader, party)
        mine = party[at] if at is not None else None
        hp_type = hidden_power(mine.ivs) if mine else None
        reason = loses_target(move, user, foe, kind, hidden_power=hp_type)
        if not reason:
            return ""
        balls = self._ball_count()
        if not balls and self._guard_warned == (foe["personality"], move):
            return ""
        self._guard_warned = (foe["personality"], move)
        safe, _risky = split_moves(move_names, pp, user, foe, kind, hidden_power=hp_type)
        return refusal(move, reason, kind, true_species(lead)[1] or "Pokémon", safe, balls)

    def _ball_count(self) -> int:
        from knowledge.one_shot import BALL_NAMES
        bag = self.reader.read_bag()
        return sum(bag.get(b, 0) for b in BALL_NAMES)     # every ball the Balls pocket can hold (Master … Premier)

    def _battle_bag_open(self) -> bool:
        """True only when the in-battle Bag is actually up: the main callback has left
        CB2_BATTLE (so it's not mid-turn) AND gBagMenuState.location ==
        ITEMMENULOCATION_BATTLE(5). (bagOpen reads 0 while open, so it's unusable.)"""
        from game.constants import Addr
        return (self.mgba.read32(Addr.GMAIN_CALLBACK2) != Addr.CB2_BATTLE
                and self.mgba.read8(Addr.BAG_MENU_STATE + Addr.BAG_LOCATION_OFF) == 5)

    def _open_battle_bag(self) -> bool:
        """Open the Bag from a battle by selecting BAG (action cursor = 1), the same
        write-cursor+A method flee_battle uses for RUN. The bag hands off across a
        controller handshake; confirm it's really up via gBagMenuState, not just a
        callback change."""
        from game.constants import Addr
        from game.menu import forced_party_screen
        from game.state import GameContext
        for _ in range(30):
            if self._battle_bag_open():
                return True
            if self.reader.detect_context() == GameContext.OVERWORLD:
                return False                 # battle ended out from under us
            if forced_party_screen(self.mgba, self.reader):
                return False                 # ours fainted while the last turn's text played: A there only says it "has no energy left"
            if self._shift_prompt_live():    # A would answer YES to 'Will you change POKéMON?' and open the party screen: using an item means staying in
                self._decline_shift_prompt()
                continue
            self._wait_idle()
            # The action-menu controller value VARIES by turn (0x08030611 on turn 1,
            # 0x0802e439 later), so don't gate on it. Instead: if the MOVE menu is up,
            # back out with B (never attack); otherwise write the BAG cursor and press
            # A — at the action menu that opens the bag, and on intro/result text it
            # just advances (the cursor write is ignored there).
            if self._menu_ctrl() == Addr.CTRL_CHOOSE_MOVE:
                self._battle_press("B")
            else:
                self.mgba.write8(Addr.ACTION_CURSOR + self._our(), Addr.ACTION_BAG)
                self.mgba.hold("A", 20)
            self.mgba.tick(6)
        return self._battle_bag_open()

    def _lead_mon(self, party=None):
        """(slot, mon) of the Pokémon on the field — gBattleMons[0]'s species, else the first one still standing (it is who a battle starts with). (None, None) if unknown."""
        try:
            party = party if party is not None else self.reader.read_party()
            hit = active_slot(self.reader, party)
            if hit is None:
                hit = next((i for i, p in enumerate(party) if can_battle(p)), None)
            return (hit, party[hit]) if hit is not None else (None, None)
        except Exception:
            log_once("battle._lead_mon", "battle._lead_mon: tolerated failure (no lead named)")
            return None, None

    def _on_field_label(self, party=None) -> str:
        """'the active Pokémon' or 'the active Pokémon (Mankey L25)': an unknown-move refusal must say WHO is out — a battle that began mid-trip (a trainer on the way to a Center) leaves the model
        thinking the Pokémon it just fought with is still the one on the field."""
        from knowledge.matchup import label
        _i, me = self._lead_mon(party)
        return f"the active Pokémon ({label(me)} L{me.level})" if me else "the active Pokémon"

    def _who_knows(self, party, key: str) -> str:
        """' <teammate> (slot N) knows <move> — switch_pokemon(...) first…' when a benched, healthy member has the move the model asked for, else ''."""
        from knowledge.matchup import label
        try:
            me_i, _me = self._lead_mon(party)
            owners = [(i, p) for i, p in enumerate(party) if i != me_i and can_battle(p) and key in [m.lower() for m in p.move_names if m]]
        except Exception:
            return ""
        if not owners:
            return ""
        i, p = owners[0]
        return (f" {label(p)} (slot {i + 1}) knows {key.title()} but is on the bench — switch_pokemon('{p.nickname or p.species_name}') puts it in (that costs your turn), "
                "or pick one of the moves above.")

    def _lead_note(self) -> str:
        """' Your lead: Mankey L25 60/60 — moves: …' for the message that hands a battle to the model mid-trip (go_to / heal / grind / quest hit an encounter), where no observation has
        been shown yet. '' when it cannot be read."""
        from game.constants import Addr
        from knowledge.matchup import label
        try:
            party = self.reader.read_party_fresh()
            for _ in range(40):                  # the game decrypts the party in place while it loads a battle: a read in that moment is garbage ("Nibbles(#5399) — moves: move_5607")
                if party and all(p.valid for p in party):
                    break
                self.mgba.tick(3)
                party = self.reader.read_party_fresh()
            else:
                return ""
            if self.mgba.read32(Addr.BATTLE_MAIN_FUNC) == Addr.BATTLE_MAIN_ACTION_SELECT:
                _i, me = self._lead_mon(party)
            else:                                # the intro: gBattleMons still holds who fought LAST (a switched-in Pokémon was named 6 times in one run); the game sends out the first one able to fight
                me = next((p for p in party if can_battle(p)), None)
        except Exception:
            log_once("battle._lead_note", "battle._lead_note: tolerated failure (no lead named)")
            return ""
        if me is None or not me.max_hp:
            return ""
        return f" Your lead: {label(me)} L{me.level} {me.current_hp}/{me.max_hp} — moves: {self._moves_with_pp(me.move_names, me.pp)}."

    def _shift_prompt_live(self) -> bool:
        """The trainer's 'Will you change POKéMON?' Yes/No box (Battle Style SHIFT) is up: the battle script sits on that `yesnobox`."""
        from game.constants import Addr
        from game.state import GameContext
        return (self.mgba.read32(Addr.BATTLE_SCRIPT_PTR) == Addr.SCRIPT_SHIFT_PROMPT
                and self.reader.detect_context() == GameContext.IN_BATTLE)

    def _decline_shift_prompt(self) -> None:
        """Answer NO (B) to the 'Will you change POKéMON?' box and let the next foe come out."""
        for _ in range(6):
            if not self._shift_prompt_live():
                break
            self.mgba.hold("B", 20)
            self.mgba.tick(20)
        self._shift_offered = False

    def _shift_offer(self) -> str:
        """The model-facing text for that box ('' = nothing worth offering): who could be sent in, free of charge."""
        from knowledge.battle import shift_switch_offer
        try:
            party = self.reader.read_party()
            idx = active_slot(self.reader, party)
            idx = -1 if idx is None else idx
            foe = self.reader.read_enemy_lead()
            left = [m.level for m in self.reader.read_enemy_party() if m.current_hp > 0]
            return shift_switch_offer(party, idx, len(left), (foe.level or 0) if foe else 0, self.reader.read_next_foe(), left)
        except Exception:
            log_once("battle._shift_offer", "battle._shift_offer: tolerated failure (declining the switch)")
            return ""

    def _battle_advance(self) -> None:
        """One 'advance' input in battle: A for text / to open FIGHT, but B when a full-screen menu is up.
        (The trainer's 'Will you switch POKéMON?' defaults to YES: A there opens the party screen; B backs
        out of it and the battle carries on.) Deliberately NO Yes/No probing here: nudging Down/Up at an
        action menu whose controller value varies by turn moves its cursor to BAG/POKéMON and the next A
        opens the wrong thing."""
        from game.constants import Addr
        if self._shift_prompt_live():            # A would answer YES and open the party screen
            self._decline_shift_prompt()
            return
        if self.mgba.read32(Addr.GMAIN_CALLBACK2) in Addr.FULLSCREEN_MENU_CB2:
            self._battle_press("B")
            return
        # The action menu REMEMBERS its cursor: after a Potion/Bag turn it sits on BAG, so the next A
        # would reopen the Bag instead of FIGHT (this stalled every fight that followed a mid-fight Potion).
        # Point it at FIGHT first; harmless when no action menu is up.
        self.mgba.write8(Addr.ACTION_CURSOR + self._our(), 0)
        self._battle_press("A")

    def _after_battle(self) -> str:
        """A battle has ended: play the evolution and the closing text through to the field. '' there — or, when the next battle starts before the field is back (a trainer had
        already seen the player: twice in run 20261223-024735), what that one is. The event stream looks first, or it never sees the gap and books both as one battle."""
        from agent import events
        from game.constants import Addr
        from game.state import GameContext
        events.observe(self.reader)
        self._settle_evolution()
        if self._advance_to_control(tries=30) != GameContext.IN_BATTLE:
            return ""
        kind = "a TRAINER battle" if self.mgba.read32(Addr.BATTLE_TYPE_FLAGS) & Addr.BATTLE_TYPE_TRAINER else "a wild battle"
        return f"That battle is over, and ANOTHER one started before you were back on the field: {kind}. {self._battle_settle()}"

    def _battle_settle(self, max_steps: int = 150) -> str:
        """Drive battle text forward to the next DECISION point and say what it is. This is what
        advance_dialog does in a battle: the model used to call it ~190 times through a gym
        trainer's faint/send-out/win text because it just answered "a battle started" and pressed
        nothing. Stops at: the action/move menu (your turn), a forced replacement screen, a pending
        move-learn, or the battle's true end (then clears post-battle text to the field)."""
        from game.constants import Addr
        from game.menu import _healthy_roster, forced_party_screen
        from game.state import GameContext
        for _ in range(max_steps):
            if forced_party_screen(self.mgba, self.reader):
                return ("Your Pokémon fainted — the game is forcing a replacement. Call "
                        f"switch_pokemon('<name or slot>'). Healthy: {_healthy_roster(self.reader)}.")
            if self.mgba.read32(Addr.GMAIN_CALLBACK2) == Addr.NAMING_CB2:
                return "Naming screen open — call enter_name('<name>') (letters/digits)."
            if self.reader.detect_context() != GameContext.IN_BATTLE:
                if self._battle_truly_over():
                    return self._after_battle() or "Battle is over — back on the field."
                self._battle_advance()           # transient (send-out / fade)
                continue
            self._wait_idle()
            if self._nickname_box_live():        # A would answer YES and then type AAAA on the keyboard
                return "The game asks 'Give a nickname to the Pokémon you caught?' — answer_prompt('yes'), then enter_name('<name>'); or answer_prompt('no')."
            learn = self._maybe_drive_learn()
            if learn:
                return learn
            if self._shift_prompt_live():        # Battle Style SHIFT: put the free switch to the model ONCE; its next action answers the box
                if not self._shift_offered and (offer := self._shift_offer()):
                    self._shift_offered = True
                    return offer
                self._decline_shift_prompt()
                continue
            if self._double():                   # each of our two is asked in turn; the engine's own phase says when (a fainted foe's place may stay empty while the other fights on)
                if self.reader.battler_choosing(self._our()):
                    return self._double_turn_line()
                self._battle_advance()
                continue
            foe = self.reader.read_enemy_lead()
            foe_down = bool(foe and foe.max_hp and foe.current_hp == 0)
            # The controller value reads CHOOSE_ACTION even while the victory / next-send-out text
            # plays (it goes stale), so with the foe down it proves nothing: keep advancing until a
            # live foe is out again or the battle ends. The same goes for our own faint: the replacement screen is still to come.
            if not foe_down and not self._ours_is_down() and self._menu_ctrl() in (
                    Addr.CTRL_CHOOSE_ACTION, Addr.CTRL_CHOOSE_ACTION_ALT, Addr.CTRL_CHOOSE_MOVE, *Addr.SAFARI_MENU):
                who = (f" Opponent: {foe.species_name} {foe.current_hp}/{foe.max_hp}."
                       if foe and foe.max_hp and foe.current_hp > 0 else "")
                return f"Battle text finished — it's your turn.{who} Call use_move / switch_pokemon / catch."
            self._battle_advance()
        return "Battle text is still running — call advance_dialog again."

    def _battle_yesno_live(self) -> bool:
        """True iff the battle's Yes/No box (the post-catch nickname prompt) is taking input.
        The box zeroes the cursor lazily and clamps at the ends, so settle first, then nudge
        Down and Up and call it live if the cursor moved on EITHER nudge. Text boxes and the
        action menu leave gBattleCommunication's cursor alone."""
        from game.constants import Addr
        cur = Addr.BATTLE_YESNO_CURSOR
        self.mgba.tick(24)
        r0 = self.mgba.read8(cur)
        self.mgba.tap("Down"); self.mgba.tick(24)
        r1 = self.mgba.read8(cur)
        self.mgba.tap("Up"); self.mgba.tick(24)
        r2 = self.mgba.read8(cur)
        return r1 != r0 or r2 != r1

    def _nickname_box_live(self) -> bool:
        """The post-catch 'Give a nickname?' box is taking input — read from the battle script, so no button is pressed to find out."""
        from game.constants import Addr
        return (self.mgba.read32(Addr.BATTLE_SCRIPT_PTR) == Addr.SCRIPT_CAUGHT_NICKNAME and self.mgba.read8(Addr.BATTLE_COMM_STATE) == 1
                and self.mgba.read32(Addr.GMAIN_CALLBACK2) == Addr.CB2_BATTLE)

    def _answer_battle_prompt(self, answer: str) -> str:
        """answer_prompt() in a battle. Its Yes/No boxes keep their own cursor, so the field driver never saw one: the free switch, a move to learn, and the
        nickname after a catch. Nothing is pressed when none of them is up."""
        yes = str(answer).strip().lower() in ("yes", "y", "true", "1", "ok", "confirm")
        if self._shift_prompt_live():
            if yes:
                return "To take the free switch, name who comes in: switch_pokemon('<name or slot>') answers the box for you."
            self._decline_shift_prompt()
            return "Answered NO — your Pokémon stays in. Call advance_dialog() until it's your turn."
        if self._delete_box_live():
            idx, mon = self._learner()
            if yes:
                note = self._resolve_move_learn()
            else:
                self._offer_learner = idx
                self._decline_at_box()
                note = f"{(mon.nickname or mon.species_name) if mon else 'Your Pokémon'} kept its moves"
            self._learn_armed, self._offer_resolved = False, self._move_to_learn()
            return f"{note}. Call advance_dialog() until it's your turn."
        if self._nickname_box_live():
            return self._answer_nickname_box(yes)
        return "No Yes/No box is open in this battle. Call advance_dialog() to move the text on, or use_move / switch_pokemon / catch if it's your turn."

    def _answer_nickname_box(self, yes: bool) -> str:
        from game.constants import Addr
        if not yes:
            self.mgba.tap("B")
            self.mgba.tick(24)
            return "Answered NO — it keeps its species name. Call advance_dialog() to finish."
        for _ in range(3):                           # cursor to YES (0), then A
            if self.mgba.read8(Addr.BATTLE_YESNO_CURSOR) == 0:
                break
            self.mgba.tap("Up")
            self.mgba.tick(8)
        self.mgba.tap("A")
        for _ in range(40):                          # the keyboard fades in over about a second
            self.mgba.tick(10)
            if self.mgba.read32(Addr.GMAIN_CALLBACK2) == Addr.NAMING_CB2:
                return "Answered YES. The naming screen is open — call enter_name('<name>')."
        return "Pressed YES but the naming screen did not open — call advance_dialog() to see where the game is."

    def _give_nickname(self, nickname: str, species: str = "", taken=()) -> str:
        """At the 'Give a nickname?' Yes/No: choose YES, wait for the keyboard, type, confirm. Never strands the battle: if the box never opens the
        prompt is declined; if the name can't be typed a pool name is tried, and failing that the keyboard is left empty (the default name)."""
        from game.constants import Addr
        from game.naming import NamingDriver
        from knowledge.nicknames import pick
        for _ in range(3):                       # cursor to YES (0), then A
            if self.mgba.read8(Addr.BATTLE_YESNO_CURSOR) == 0:
                break
            self.mgba.tap("Up"); self.mgba.tick(8)
        self.mgba.tap("A")
        nd = NamingDriver(self.mgba)
        for _ in range(40):                      # screen fades in over ~1s
            self.mgba.tick(10)
            if nd.active():
                break
        if not nd.active():
            self.mgba.tap("B"); self.mgba.tick(12)                       # the A was dropped: decline the box so the battle can end
            return "(nickname screen never opened — skipped naming)"
        out = nd.enter_name(nickname)
        if out.startswith("Named") or not nd.active():
            return out
        backup = pick(species, [*taken, nickname])                      # typing failed: a pool name is always typeable
        retry = nd.enter_name(backup)
        if retry.startswith("Named"):
            return f"{retry} (the first pick couldn't be typed: {out})"
        nd.abort()
        return f"(couldn't type a nickname — {out}) The default name was kept."

    def _enter_name(self, name: str) -> str:
        """Type `name` on the naming screen if it is open (nickname / player / rival name)."""
        from game.naming import NamingDriver
        if self._gift_nick and (out := self._gift_nick_enter(name)) is not None:
            return out
        return NamingDriver(self.mgba).enter_name(name)

    def _choose_ball(self, name: str) -> tuple[int, int, str]:
        """(item id, row in the Balls pocket, refusal). No `name` = the top ball that is NOT the Master Ball: there is only one, so it is thrown only when asked for."""
        from knowledge.one_shot import BALL_NAMES, MASTER_BALL, ball_id
        pocket = [i for i, _ in self.reader.read_balls_pocket()]
        if not pocket:
            return 0, 0, "No Poké Balls — buy some at a Mart with shop(), then catch."
        have = ", ".join(BALL_NAMES.get(i, f"#{i}") for i in pocket)
        if name:
            want = ball_id(name)
            if want not in pocket:
                return 0, 0, f"No '{name}' in your Balls pocket (you have: {have}). No ball was thrown."
        else:
            want = next((i for i in pocket if i != MASTER_BALL), None)
            if want is None:
                return 0, 0, ("Only your Master Ball is left, and it is never thrown unless you ask for it: catch(ball='Master Ball') if this one is worth it, "
                              "or buy other balls with shop(). No ball was thrown.")
        return want, pocket.index(want), ""

    def _catch(self, nickname: str = "", ball: str = "") -> str:
        """Throw a Poké Ball at the wild Pokémon. Opens the Bag, switches to the Poké
        Balls pocket (via gBagMenuState.pocket), throws `ball` (see _choose_ball), and reports the
        outcome (caught / broke free). Weaken the foe with use_move first for a better
        rate. Can't catch trainer battles. With `nickname`, answers YES to the post-catch
        "give a nickname?" prompt and types it on the naming screen (else declines it)."""
        from game.constants import Addr
        from game.menu import _healthy_roster, forced_party_screen
        from game.state import GameContext
        if forced_party_screen(self.mgba, self.reader):              # the lead fainted: the game is forcing a replacement and no ball can be thrown until it is chosen
            return ("Your Pokémon fainted — the game is forcing a replacement before you can throw anything. Call "
                    f"switch_pokemon('<name or slot>') first, then catch() again. Healthy: {_healthy_roster(self.reader)}.")
        if self.reader.detect_context() != GameContext.IN_BATTLE:
            return "Not in a battle — you can only catch a wild Pokémon during its battle."
        if self.mgba.read32(Addr.BATTLE_TYPE_FLAGS) & Addr.BATTLE_TYPE_TRAINER:
            return "You can't catch a trainer's Pokémon — only wild ones. Win with use_move."
        if self.mgba.read32(Addr.BATTLE_TYPE_FLAGS) & Addr.BATTLE_TYPE_GHOST:        # a watched run threw 18 Poké Balls at it ("It broke free!" every time) until the watchdog fired
            return "That's the Pokémon Tower's ghost Marowak: it dodges every ball (it can't be caught), so a ball is wasted and nothing is learned. Defeat it with use_move (or switch_pokemon / use_item), then carry on."
        if self.nuzlocke:
            if refusal := self.nuzlocke.refuse_catch():
                return refusal
            if not nickname.strip():
                return "NUZLOCKE: every catch gets a nickname — call catch(nickname='...') (in the Safari Zone: safari('ball', nickname='...')). No ball was thrown."
        safari = bool(self.mgba.read32(Addr.BATTLE_TYPE_FLAGS) & Addr.BATTLE_TYPE_SAFARI)
        balls0 = self.mgba.read8(Addr.SAFARI_BALLS) if safari else self._ball_count()
        if balls0 <= 0:
            if not safari and self._catch_kind() == "one_shot" and not self.nuzlocke:     # a reload puts the balls back: buying now would only be lost with it
                from knowledge.one_shot import DOORSTEP_SLOT, SAVE_SLOT
                return (f"No Poké Balls left, but this fight can be redone: load_state({SAVE_SLOT}) goes back to its start and load_state({DOORSTEP_SLOT}) to the walk-up (both put your balls "
                        "back). Put it to sleep first this time.")
            return ("No Safari Balls left — run, or walk out of the Safari Zone." if safari
                    else "No Poké Balls — buy some at a Mart with shop(), then catch.")
        party_before = len(self.reader.read_party())
        try:
            lead = self.reader.read_enemy_lead()
            foe_pid = lead.personality                               # identifies the new catch afterwards (IV report)
            foe_shiny = bool(getattr(lead, "is_shiny", False))
        except Exception:
            log_once("battle._catch", "battle._catch: tolerated failure (continuing with a default)")
            foe_pid, foe_shiny = 0, False
        # Vet the nickname BEFORE spending a ball: the naming keyboard only types letters, digits,
        # space and . , ! ? — and the model's first idea is often just the species name ("Zubat",
        # "Kakuna1"). Refuse ONCE per species with the reason (no ball thrown) so it invents something
        # better; a second try is accepted as sanitized, so this can never loop.
        shortened = ""
        if nickname:
            from knowledge.nicknames import MAX_NAME as MAX_NICK, _clean as _clean_nick, critique, pick, sanitize, shorten, suggest, usable
            foe = self.reader.read_enemy_lead()
            species = (true_species(foe)[1] or "") if foe else ""
            taken = [p.nickname for p in self.reader.read_party()]
            if len(_clean_nick(nickname)) > MAX_NICK:                   # too long is not worth a refusal (it cost a call three times in a watched run): cut it ourselves
                short = shorten(nickname)
                if usable(short, taken):
                    shortened, nickname = f" (nickname shortened to '{short}': the keyboard takes {MAX_NICK} characters)", short
            why = critique(nickname, species, taken)
            asked = self._nick_refused
            if why and asked != species:
                self._nick_refused = species
                ideas = ", ".join(suggest(species, taken, 4))
                return (f"No ball thrown — {why}. Pick a more inventive nickname for this {species or 'Pokémon'} "
                        "(a pun, a pop-culture nod, a funny title — it needn't have anything to do with the species; max 10 chars, "
                        f"letters/digits/space/. , ! ? only). Ideas to take or remix: {ideas}. Then call catch(nickname=...) again.")
            self._nick_refused = None
            nickname = sanitize(nickname)
            if not usable(nickname, taken):                          # nothing typeable / unique survived the clean-up: pick one for it
                nickname = pick(species, taken)
        if safari:
            committed = self._safari_commit("ball")
            for _ in range(30):                      # the counter drops when the throw is executed, a moment after the choice
                if self.mgba.read8(Addr.SAFARI_BALLS) < balls0:
                    break
                self.mgba.tick(10)
            if not committed or self.mgba.read8(Addr.SAFARI_BALLS) >= balls0:
                self._exit_battle_menus()
                return "Couldn't throw a Safari Ball this time — you're back in the battle; try again."
        else:
            ball_item, ball_row, refusal = self._choose_ball(ball)
            if refusal:
                return refusal
            thrown = lambda: self.reader.read_bag().get(ball_item, 0) < held          # noqa: E731
            held = self.reader.read_bag().get(ball_item, 0)
            if not self._open_battle_bag():
                if forced_party_screen(self.mgba, self.reader):
                    return ("Your Pokémon fainted before you could throw — the game is forcing a replacement. Call "
                            f"switch_pokemon('<name or slot>') first, then catch() again. Healthy: {_healthy_roster(self.reader)}.")
                return self._battle_ended_first("No ball was thrown") or "Couldn't open the Bag in battle — try catch again."
            self._wait_idle()
            self.mgba.tick(12)
            # Switch to the Poké Balls pocket (Right cycles Items→Key Items→Balls).
            SD = Addr.BAG_MENU_STATE
            for _ in range(8):
                if self.mgba.read16(SD + Addr.BAG_POCKET_OFF) == Addr.BAG_POCKET_BALLS:
                    break
                self.mgba.tap("Right")
                self._wait_idle()
                self.mgba.tick(8)
            if self.mgba.read16(SD + Addr.BAG_POCKET_OFF) != Addr.BAG_POCKET_BALLS:
                self._exit_battle_menus()
                return "Couldn't reach the Poké Balls pocket — try catch again."
            if not self._bag_cursor_to(ball_row, pocket=Addr.BAG_POCKET_BALLS):
                self._exit_battle_menus()
                return "Couldn't reach that ball in the pocket — try catch again."
            # Throw the ball. Selecting the ball opens a USE/CANCEL context menu (USE is
            # the default); A there throws it. Press A until a ball is actually consumed —
            # self-verifying, so a dropped input in the list→context→USE chain just means
            # another press instead of stranding us mid-menu (the old flaky spot).
            self._wait_idle()
            for _ in range(10):
                self.mgba.tap("A")
                self._wait_idle()
                self.mgba.tick(10)
                if thrown():
                    break
            if not thrown():
                self._exit_battle_menus()
                return ("Couldn't throw the ball this time — you're back in the battle; "
                        "try catch() again.")
        if not safari:
            self._ball_thrown_at = foe_pid
        # A ball was thrown. Resolve using gBattleOutcome — the ONLY reliable verdict:
        # a transient action-menu handler flickers through even a successful catch, and
        # the party count lags. It turns B_OUTCOME_CAUGHT once the nickname box is answered.
        # Advance with B only — it advances capture/broke-free/Pokédex text, declines
        # the "give a nickname?" prompt, and is a harmless no-op at the action menu
        # (unlike A, which would attack). If the outcome stays 0 through the loop, the
        # mon broke free (still battling).
        OUTCOME = Addr.BATTLE_OUTCOME
        caught = False
        named = ""
        menu_seen = wobble_seen = 0
        for _ in range(60 if not nickname else 120):
            self._wait_idle()
            self.mgba.tick(10)
            if self.mgba.read8(OUTCOME) == Addr.B_OUTCOME_CAUGHT:
                caught = True
                if not nickname or named:
                    break            # (with a nickname the Yes/No prompt is still ahead)
            if self.reader.detect_context() == GameContext.OVERWORLD:
                break
            if not caught and forced_party_screen(self.mgba, self.reader):
                break                        # the ball broke free and the foe's reply KO'd our lead: the forced party screen ignores B — pressing on only burns the watchdog's budget
            # Probe for the post-catch Yes/No only while it can be on screen. The probe nudges Down/Up,
            # which at the battle ACTION menu moves its cursor (BAG <-> RUN): after a broken-free ball
            # that bounced the cursor between Bag and Run for ~120 iterations. So skip it whenever the
            # action/move menu is actually up (a broken-free ball returns there).
            ctrl = self._menu_ctrl()
            at_menu = ctrl in (Addr.CTRL_CHOOSE_ACTION, Addr.CTRL_CHOOSE_ACTION_ALT, Addr.CTRL_CHOOSE_MOVE, *Addr.SAFARI_MENU)
            # A ball that broke free drops back to the REAL action menu (0x0802E439 / the move menu / the Safari menu) and stays there. A successful catch parks the controller on
            # the turn-1 action value (0x08030611) while the ball wobbles — 7 iterations at the usual pace, 9+ when an iteration is a little shorter (live-traced: the watched Gastly catch
            # was judged "broke free" at the 10th, the game went on to ask 'Give a nickname?', and the next tool's A presses typed AAAAAAAA). So a verdict needs a long run at the
            # real menu; the turn-1 value alone only counts when it lasts far longer than any wobble.
            real_menu = ctrl in (Addr.CTRL_CHOOSE_ACTION_ALT, Addr.CTRL_CHOOSE_MOVE, *Addr.SAFARI_MENU)
            menu_seen = menu_seen + 1 if (real_menu and not caught) else 0
            wobble_seen = wobble_seen + 1 if (ctrl == Addr.CTRL_CHOOSE_ACTION and not caught) else 0
            if menu_seen >= 10 or wobble_seen >= 30:      # B is still pressed up to here: the value reads "menu" for a moment DURING the throw text too, where B advances it — skipping those presses stalled five live catch tests
                break
            box = (safari or bool(nickname)) and not at_menu and not named and self._battle_yesno_live()      # probed ONCE: the probe itself runs frames
            if nickname and box:
                named = self._give_nickname(nickname, species, taken)    # YES -> naming screen -> OK
                continue
            # Safari battle text waits for A (B does nothing there), but the post-catch "nickname?" box must still be declined with B. A goes ONLY to the text controller, read
            # NOW: the probe above ran frames, and an A decided on the old reading met the Safari menu and threw a second ball.
            text = safari and not box and self._menu_ctrl() == Addr.CTRL_SAFARI_TEXT
            self.mgba.tap("A" if text else "B")
        if not caught and forced_party_screen(self.mgba, self.reader):
            return ("It broke free — and your Pokémon fainted. The game is forcing a replacement: call "
                    f"switch_pokemon('<name or slot>'), then weaken it more and catch() again. Healthy: {_healthy_roster(self.reader)}.")
        self._exit_battle_menus()            # clear any prompt; never strand in a menu
        if caught or self.mgba.read8(OUTCOME) == Addr.B_OUTCOME_CAUGHT or named.startswith("Named"):
            if self.nuzlocke:
                self.nuzlocke.caught()
            extra = f" {named}" if named else ""
            extra += shortened
            quality = self._caught_quality(foe_pid)
            if quality:
                extra += f" {quality}"
            try:
                from agent import events
                foe0 = events.current_foe() or (self._current_opponent or "").title() or "Pokémon"
                events.emit("catch", ("✨ SHINY " if foe_shiny else "") + f"CAUGHT {foe0}" + (f" — {named.strip(' .')}" if named else "")
                            + (" (party full → PC box)" if party_before >= 6 else "")
                            + (f" · {quality.split(' — ')[0].replace('Quality: ', '')}" if quality else ""), species=foe0)
            except Exception:
                log_once("battle._catch", "battle._catch: tolerated failure (continuing with a default)")
                pass
            if foe_shiny:
                extra = " ✨ It was a SHINY!" + extra
            if party_before >= 6:
                return ("Gotcha! Caught the wild Pokémon — your party was full, so it was sent to the PC "
                        f"box — see pc('list'), and pc('swap') / pc('withdraw') to bring it into the team.{extra}")
            return f"Gotcha! Caught the wild Pokémon — it's on your team now.{extra}"
        if (self.reader.detect_context() == GameContext.IN_BATTLE and not self.mgba.read8(OUTCOME)
                and self._menu_ctrl() not in (Addr.CTRL_CHOOSE_ACTION, Addr.CTRL_CHOOSE_ACTION_ALT, Addr.CTRL_CHOOSE_MOVE, *Addr.SAFARI_MENU)):
            return ("The ball's result is still playing out — the game is not back at the action menu yet, so it did NOT break free (so far). Call advance_dialog() until it finishes "
                    "(if it asks 'Give a nickname?', answer_prompt('yes') then enter_name('<name>'); or answer_prompt('no')). Do NOT use_move yet: its A presses would type into the prompt.")
        if self.reader.detect_context() != GameContext.IN_BATTLE:
            return "It broke free and got away — the battle is over." + (f" {self.mgba.read8(Addr.SAFARI_BALLS)} Safari Balls left." if safari else "")
        if safari:
            return (f"It broke free! {self.mgba.read8(Addr.SAFARI_BALLS)} Safari Balls left: safari('ball') again, or safari('bait' / 'rock' / 'run').")
        return ("It broke free! Throw again with catch(), or first weaken it / put it to sleep with use_move (it now refuses "
                "a move that would faint it; only a critical hit, about 1 in 16, still can).")

    # ── Safari Zone battles ──────────────────────────────────────────────────────────────────────────
    # The Safari battle menu is BALL / BAIT / GO NEAR / RUN: no moves, no party, no Bag. BALL throws a Safari Ball (30 per
    # visit), BAIT halves the catch rate but calms the foe (it flees less), GO NEAR (throw a rock) doubles the catch rate but
    # angers it (it flees more), RUN always works. `catch()` and `flee_battle()` map onto BALL and RUN in this mode.
    def _in_safari_battle(self) -> bool:
        from game.constants import Addr
        from game.state import GameContext
        return (self.reader.detect_context() == GameContext.IN_BATTLE
                and bool(self.mgba.read32(Addr.BATTLE_TYPE_FLAGS) & Addr.BATTLE_TYPE_SAFARI))

    def _safari_commit(self, action: str) -> bool:
        """Wait for the Safari menu, put its cursor on `action` and press A — ONCE per attempt (A at the menu commits whatever the
        cursor is on, so it is never pressed to "advance text"). True once the controller has visibly taken the turn (it left the
        menu for a moment) or the battle ended; False if the menu never came up or the press never registered."""
        from game.constants import Addr
        from game.state import GameContext

        def over() -> bool:
            return self.reader.detect_context() != GameContext.IN_BATTLE or bool(self.mgba.read8(Addr.BATTLE_OUTCOME))

        for _attempt in range(3):
            waiting = 0
            for _ in range(90):                  # the menu comes after the intro / the previous turn's text, which may wait for A
                if over():
                    return True
                self._wait_idle()
                ctrl = self._menu_ctrl()
                if ctrl in Addr.SAFARI_MENU:
                    break
                waiting = waiting + 1 if ctrl == Addr.CTRL_SAFARI_TEXT else 0
                if waiting >= 8:                 # long enough to be waiting for a button, not printing
                    self.mgba.write8(Addr.ACTION_CURSOR + self._our(), Addr.SAFARI_CURSOR[action])      # so an A that meets the menu does what was asked
                    self.mgba.tap("A")
                    waiting = 0
                self.mgba.tick(10)
            else:
                return False
            self.mgba.write8(Addr.ACTION_CURSOR + self._our(), Addr.SAFARI_CURSOR[action])
            self.mgba.hold("A", 20)
            for _ in range(25):                  # the turn shows as the controller leaving the menu values for a while
                if over() or self._menu_ctrl() not in Addr.SAFARI_MENU:
                    return True
                self.mgba.tick(2)
        return False

    def _safari(self, action: str, nickname: str = "") -> str:
        """safari(action): ball | bait | rock | run — one turn of a Safari Zone battle."""
        from game.constants import Addr
        from game.state import GameContext
        action = str(action or "").lower().strip().replace("go near", "rock").replace("throw ", "")
        if action not in Addr.SAFARI_CURSOR:
            return "safari(action) is one of: ball (throw a Safari Ball), bait, rock, run."
        if not self._in_safari_battle():
            return "Not in a Safari Zone battle."
        if action == "ball":
            return self._catch(nickname)
        if action == "run":
            return self._flee_battle()
        foe = self.reader.read_enemy_lead()
        name = (foe.species_name if foe else "") or "the Pokémon"
        if not self._safari_commit(action):
            return "The Safari menu didn't come up — try again."
        waiting = 0
        for _ in range(120):                      # the throw and the foe's reaction play out; wait for the next menu
            self._wait_idle()
            if self.reader.detect_context() != GameContext.IN_BATTLE or self.mgba.read8(Addr.BATTLE_OUTCOME):
                for _ in range(30):               # the battle is over: let the fade finish
                    if self.reader.detect_context() != GameContext.IN_BATTLE:
                        break
                    self.mgba.tick(20)
                self._advance_to_control(tries=12)          # the fade back to the field
                return f"{name} ran away (the battle is over) — carry on."
            ctrl = self._menu_ctrl()
            if ctrl in Addr.SAFARI_MENU:
                break
            waiting = waiting + 1 if ctrl == Addr.CTRL_SAFARI_TEXT else 0
            if waiting >= 12:                     # the reaction text waits for A
                self.mgba.write8(Addr.ACTION_CURSOR + self._our(), Addr.SAFARI_CURSOR[action])
                self.mgba.tap("A")
                waiting = 0
            self.mgba.tick(10)
        balls = self.mgba.read8(Addr.SAFARI_BALLS)
        what = ("threw bait — it eats, so it is LESS likely to flee but HARDER to catch (catch rate halved)" if action == "bait" else
                "threw a rock — it is angry: EASIER to catch (rate doubled) but MORE likely to flee")
        return f"You {what}. {name} is still here. {balls} Safari Balls left."

    def _caught_quality(self, pid: int) -> str:
        """'Quality: good (71%) — IV 64% […], Jolly (helps its physical role); vs your Pidgey (55%): a clear upgrade.'
        for the Pokémon just caught (found by personality value in the party or the PC). Reported AFTER the catch — a
        human has no IV readout before it — see config.IV_PEEK_BEFORE_CATCH for the opt-in pre-catch peek."""
        if not pid:
            return ""
        try:
            from knowledge.mon_quality import assess, compare_text
            party = self.reader.read_party()
            mon = next((p for p in party if p.personality == pid), None)
            if mon is None:
                mon = next((b for b in self.reader.read_boxes() if b.get("personality") == pid), None)
            q = assess(mon) if mon is not None else None
            if q is None:
                return ""
            others = [p for p in party if p.personality != pid]
            cmp = compare_text(mon, others)
            return f"Quality: {q.summary()}" + (f"; {cmp}" if cmp else "") + "."
        except Exception:
            log_once("battle._caught_quality", "battle._caught_quality: tolerated failure (continuing with a default)")
            return ""

    @staticmethod
    def _resolve_party_target(target: str, party) -> int | None:
        """0-based party slot for a slot number / species / nickname, or None (see knowledge.targets for the one rule)."""
        from knowledge.targets import resolve_mon
        return resolve_mon(target, party).index

    @staticmethod
    def _pick_party(target: str, party) -> tuple:
        """(0-based slot or None, the message to return when None) — names an ambiguity instead of guessing."""
        from knowledge.targets import resolve_mon
        pick = resolve_mon(target, party)
        return pick.index, pick.error

    def _open_party_menu(self) -> bool:
        """Open the party menu from a battle by selecting POKEMON (action cursor = 2),
        the same looped write-cursor+A method _open_battle_bag uses for BAG. Confirms
        via the callback leaving CB2_BATTLE (the party screen has its own callback)."""
        from game.constants import Addr
        opened = False
        for _ in range(30):
            if self._battle_truly_over():
                return False                      # battle ended out from under us: the screen that comes up next is the field, not the party
            if self.mgba.read32(Addr.GMAIN_CALLBACK2) != Addr.CB2_BATTLE:
                opened = True
                break                             # the party screen is coming up
            self._wait_idle()
            if self._menu_ctrl() == Addr.CTRL_CHOOSE_MOVE:
                self._battle_press("B")           # back out of the move menu; never attack
            else:
                self.mgba.write8(Addr.ACTION_CURSOR + self._our(), Addr.ACTION_POKEMON)
                self.mgba.hold("A", 20)
            self.mgba.tick(6)
        if not opened:
            return False
        # The party screen transitions through a LOADING callback before it becomes
        # interactive; returning too early leaves inputs ignored (a switch froze here).
        # Settle until gMain.callback2 stops changing (and is no longer CB2_BATTLE).
        prev = None
        for _ in range(20):
            cb = self.mgba.read32(Addr.GMAIN_CALLBACK2)
            if cb != Addr.CB2_BATTLE and cb == prev:
                return True                       # stable, interactive party screen
            prev = cb
            self.mgba.tick(6)
        return self.mgba.read32(Addr.GMAIN_CALLBACK2) != Addr.CB2_BATTLE

    def _battle_display_slot(self, field_slot: int) -> int:
        """Map a field-order party slot to its on-screen slot in the in-battle party menu.

        The menu lists mons in BATTLE order via gBattlePartyCurrentOrder (packed nibbles:
        display slot → field party id; slot even → high nibble, odd → low nibble). It's
        identity at battle start but a switch permutes it, so field slot and display slot
        diverge (#120). Returns the display slot whose party id == field_slot; falls back
        to identity if none matches (e.g. read glitch)."""
        from game.constants import Addr

        def order_pid(s: int) -> int:
            b = self.mgba.read8(Addr.BATTLE_PARTY_ORDER + (s >> 1))
            return (b & 0xF) if (s & 1) else (b >> 4)

        # Two layouts occur and a blind remap breaks one of them (live repro: a forced switch
        # after a faint targeted the FAINTED mon's slot and failed forever): right after a
        # voluntary switch gPlayerParty is still in field order and the menu follows
        # gBattlePartyCurrentOrder, but once the game has physically swapped gPlayerParty the
        # menu is simply in party order and remapping again double-counts. Decide which one is
        # live by checking which layout puts the ACTIVE battler's species in menu slot 0 (the
        # cursor's starting point, and where the active mon always sits).
        try:
            party = self.reader.read_party()
            active = active_slot(self.reader, party)
            phys_ok = active == 0
            p0 = order_pid(0)
            map_ok = active is not None and p0 == active
            if phys_ok and not (map_ok and p0 != 0):
                return field_slot
        except Exception:
            log_once("battle._battle_display_slot", "battle._battle_display_slot: tolerated failure (continuing with a default)")
            pass
        for s in range(6):
            if order_pid(s) == field_slot:
                return s
        return field_slot

    def _send_next_mon(self) -> str | None:
        """Resolve the FORCED replacement screen after a faint by sending the healthiest
        remaining Pokémon. Returns the switch result, or None if no forced screen is up."""
        from game.menu import forced_party_screen
        if not forced_party_screen(self.mgba, self.reader):
            return None
        party = self.reader.read_party()
        alive = [(i, p) for i, p in enumerate(party) if can_battle(p)]
        if not alive:
            return None
        alive = [(i, p) for i, p in alive if not self._nuzlocke_dead(p)] or alive      # (only dead ones left standing: the game insists on a choice)
        from game.constants import Addr
        if self.mgba.read32(Addr.BATTLE_TYPE_FLAGS) & Addr.BATTLE_TYPE_DOUBLE:      # two battlers are out (party slots 1-2 at the start): bring in someone on the bench
            alive = [(i, p) for i, p in alive if i >= 2] or alive
        i, _p = max(alive, key=lambda ip: (ip[1].current_hp / max(ip[1].max_hp, 1), ip[1].level))
        return self._switch_pokemon(str(i + 1))

    def _await_turn_end(self, max_frames: int = 5400) -> None:
        """Run frames (no input) until the turn has finished playing: the engine is back at action selection, the battle is over, or the screen
        is waiting on us (a KO, a level-up, a move-learn prompt). The controller func alone is not enough — it still reads CHOOSE_ACTION just
        after our move commits, so when we outspeed the foe the summary used to report our HP from before its reply. The cap is only a backstop: a turn with a status move, Leech
        Seed and a stat drop measured 1,710 frames, and the old cap of 1,500 reported the HP from the middle of it."""
        from game.constants import Addr
        from game.state import GameContext
        still = 0
        for _ in range(max_frames // 15):
            if self.reader.detect_context() != GameContext.IN_BATTLE:
                return
            if self.mgba.read32(Addr.BATTLE_MAIN_FUNC) == Addr.BATTLE_MAIN_ACTION_SELECT:
                return
            if self._menu_ctrl() in Addr.SAFARI_MENU:
                return
            foe = self.reader.read_enemy_lead()
            down = bool(foe and foe.max_hp and foe.current_hp == 0) or (
                self.mgba.read16(Addr.BATTLE_MON0_SPECIES + 0x2C) and self.reader.read_active_battle_hp() == 0)
            # someone is at 0 HP: give the faint a moment to play, then hand over — what follows may wait for a press
            still = still + 1 if down else 0
            if still >= 12:
                return
            self.mgba.tick(15)

    def _ours_is_down(self) -> bool:
        """Our battler has fainted and the engine is not asking for a turn (in a double battle it still can: the partner fights on)."""
        from game.constants import Addr
        return bool(self.mgba.read16(Addr.BATTLE_MON0_SPECIES + 0x2C) and self.reader.read_active_battle_hp() == 0
                    and self.mgba.read32(Addr.BATTLE_MAIN_FUNC) != Addr.BATTLE_MAIN_ACTION_SELECT)

    def _item_turn_summary(self) -> str:
        """An item spends the turn: report the HP after the foe's reply, as use_move does. The engine still reads "choose an action" for a moment after the Bag closes."""
        from game.constants import Addr
        from game.state import GameContext
        for _ in range(30):
            if self.reader.detect_context() != GameContext.IN_BATTLE or self.mgba.read32(Addr.BATTLE_MAIN_FUNC) != Addr.BATTLE_MAIN_ACTION_SELECT:
                break
            self.mgba.tick(6)
        return self._turn_summary()

    def _turn_summary(self) -> str:
        """One line after a move resolves: both HP and the explicit next step. The model used to
        get a bare "Used Vine Whip." mid-gym-trainer fight, decide it had to wait/press A, and
        burn ~20 calls idling instead of attacking again."""
        from game.constants import Addr
        from game.state import GameContext
        if self._double():
            return self._double_summary()
        try:
            # Let the whole turn play out (our hit, the foe's reply) — until the next action menu
            # is up — so the HP numbers reflect it rather than lagging one exchange behind.
            self._await_turn_end()
            self.mgba.tick(20)
            if self.reader.detect_context() != GameContext.IN_BATTLE:
                return ""
            foe = self.reader.read_enemy_lead()
            mine = self.reader.read_active_battle_hp()
            mx = self.mgba.read16(Addr.BATTLE_MON0_SPECIES + 0x2C)
            bits = []
            if foe and foe.max_hp:
                bits.append("foe fainted" if foe.current_hp == 0
                            else f"foe {shown_name(foe) or '?'} {foe.current_hp}/{foe.max_hp}")
            if mx:
                bits.append(f"yours {mine}/{mx}")
            if not bits:
                return ""
            if mx and mine == 0 and self._ours_is_down():
                # OUR Pokémon is down (the foe's reply, poison, recoil…): no move can be used, so never say "call use_move again". Drive to the replacement screen.
                after = self._battle_settle()
                lost = "Your last Pokémon fainted and you blacked out. " if self.mgba.read8(Addr.BATTLE_OUTCOME) in (Addr.B_OUTCOME_LOST, Addr.B_OUTCOME_DREW) else ""
                return f" [{'; '.join(bits)}] {lost}{after}"
            if foe and foe.max_hp and foe.current_hp == 0:
                # The foe is down: the win text / the trainer's next send-out still has to play.
                # Drive it to the next decision point NOW rather than leaving the model to guess
                # (it spent ~190 calls pressing advance_dialog on this exact screen).
                species = self.mgba.read16(Addr.BATTLE_MON0_SPECIES)
                after = self._battle_settle()
                # A Self-Destruct downs the foe before its damage lands on us: the HP read above can be from before it (a run was told 109 HP with 40 left).
                if mx and self.mgba.read16(Addr.BATTLE_MON0_SPECIES) == species and (now := self.reader.read_active_battle_hp()) < mine:
                    bits[-1] = f"yours {now}/{mx}"
                return f" [{'; '.join(bits)}] {after}"
            warn = ""
            try:
                from knowledge.party import low_hp_switch_hint
                party = self.reader.read_party()
                idx = active_slot(self.reader, party)
                warn = low_hp_switch_hint(party, -1 if idx is None else idx, mine, mx, (foe.level or 0) if foe else 0, self._battle_types()[1])
            except Exception:
                log_once("battle._turn_summary.hint", "battle._turn_summary: switch hint unavailable (continuing without it)")
            return (f" [{'; '.join(bits)}] Still in battle — call use_move again (do NOT press A or wait)."
                    + (f" {warn}" if warn else ""))
        except Exception:
            log_once("battle._turn_summary", "battle._turn_summary: tolerated failure (continuing with a default)")
            return ""

    def _battle_party_cursor_to(self, disp_slot: int, tries: int = 14) -> bool:
        """Move the party-menu cursor to a display slot and confirm it STAYED there. The cursor
        variable lags the input by a frame or two and the first press after the screen opens is
        often swallowed, so a fixed tick between taps made the old loop press twice (overshooting)
        or act on a stale read (live: switches to slot 2 'randomly' failed). Wait for two
        identical reads before trusting the cursor, and tap once per settled state."""
        from game.constants import Addr

        def settled() -> int:
            prev, cur = -1, self.mgba.read8(Addr.PARTY_FIELD_SLOT)
            for _ in range(8):
                if cur == prev:
                    break
                self.mgba.tick(8)
                prev, cur = cur, self.mgba.read8(Addr.PARTY_FIELD_SLOT)
            return cur

        for _ in range(tries):
            cur = settled()
            if cur == disp_slot:
                return True
            self.mgba.tap("Down" if cur < disp_slot else "Up")
            self._wait_idle()
            self.mgba.tick(14)
        return settled() == disp_slot

    def _switch_pokemon(self, target: str) -> str:
        """Switch the active Pokémon in battle to another party member (by species name
        or 1-based slot). Opens the party menu (POKEMON), moves the cursor to the target
        slot, selects it, and confirms SHIFT — then verifies the active battler's species
        actually changed. Switching uses your turn (the opponent gets a free hit), so do
        it to gain a type advantage or save a low mon, not casually."""
        from game.constants import Addr
        from game.state import GameContext
        from game.menu import forced_party_screen
        from game.constants import SPECIES_NAMES
        from knowledge.matchup import switch_options
        forced = forced_party_screen(self.mgba, self.reader)
        if not forced and self.reader.detect_context() != GameContext.IN_BATTLE:
            # The model often calls this a moment after a battle ENDS (the fade / level-up text still reads as "not the field"): settle first, then say where we really are
            # (a watched run called it five times in a row and got the same one-line refusal each time).
            if self._advance_to_control(tries=20) != GameContext.IN_BATTLE:
                where = tuple(self.reader.read_current_map())
                return (f"There is no battle to switch in — it is over and you're on the field at map {where[0]}/{where[1]}. To change who leads, reorder_party('<pokemon>'); "
                        "to heal, heal(); to carry on, go_to(...) / grind() / quest(...).")
        shift = not forced and self._shift_prompt_live()           # the trainer's 'Will you change POKéMON?' box: YES opens the party screen, free of charge
        party = self.reader.read_party()
        if len(party) < 2:
            return "You only have one Pokémon — nothing to switch to. Catch a team first."
        if not forced and not shift and self._battle_trapped():
            return self._trapped_message("switch")
        if not forced and not shift and (held := self._switch_blocker()):
            return held
        slot, err = self._pick_party(target, party)
        if slot is None:
            return err
        mon = party[slot]
        if getattr(mon, "is_egg", False):
            return ("That is an Egg — it cannot battle. "
                    f"{switch_options(party, self.reader.read_active_battle_species(), active_slot(self.reader, party))}")
        if mon.current_hp == 0:
            return (f"{mon.species_name} has fainted — it cannot be sent out. "
                    f"{switch_options(party, self.reader.read_active_battle_species(), active_slot(self.reader, party))}")
        if self._nuzlocke_dead(mon) and any(q.current_hp > 0 and not self._nuzlocke_dead(q) for q in party):
            return f"NUZLOCKE: {mon.nickname or mon.species_name} died — it cannot fight again. Send out someone else."
        battler = self._our()
        mon_at = Addr.BATTLE_MON0_SPECIES + Addr.BATTLE_MON_SIZE * battler
        active_species = self.mgba.read16(mon_at)
        double = self._double()
        if double and slot == self.reader.read_party_slot_of(2 - battler, party):
            return f"{mon.species_name} is already on the field: in a two-on-two battle it fights beside this one. {switch_options(party, active_species, active_slot(self.reader, party))}"
        out_slot = active_slot(self.reader, party)
        if slot == out_slot and not forced:
            return f"{mon.species_name} is already the one battling. {switch_options(party, active_species, out_slot)}"
        twin = mon.species_id == active_species          # the species alone would read as "already in": the personality value has to change too

        def is_out() -> bool:
            return (self.mgba.read16(mon_at) == mon.species_id
                    and (not twin or self.mgba.read32(mon_at + 0x48) == mon.personality))
        if forced:
            # A on the fainted lead leaves "<mon> has no energy left to battle!" on screen (live: a run pressed A 300×), and
            # while that box is up Down/Up do not move the party cursor. B dismisses it and is harmless at the root screen
            # ("Choose a POKéMON." — B cannot cancel a forced choice).
            for _ in range(2):
                self.mgba.tap("B")
                self._wait_idle()
                self.mgba.tick(20)
        if shift:
            self._shift_offered = False
            for _ in range(4):                    # YES (the cursor starts there) → the optional party screen
                self.mgba.hold("A", 20)
                for _ in range(12):
                    self.mgba.tick(10)
                    if self.mgba.read32(Addr.GMAIN_CALLBACK2) == Addr.CB2_PARTY_MENU:
                        break
                if self.mgba.read32(Addr.GMAIN_CALLBACK2) == Addr.CB2_PARTY_MENU:
                    break
            if self.mgba.read32(Addr.GMAIN_CALLBACK2) != Addr.CB2_PARTY_MENU:
                self._decline_shift_prompt()
                return "Couldn't open the free-switch party screen — the trainer's Pokémon comes out; use_move to carry on."
        elif not forced and not self._open_party_menu():
            return self._battle_ended_first("No switch was made") or "Couldn't open the party menu — try switch_pokemon again."
        self._wait_idle()
        self.mgba.tick(30)                        # let the party screen settle
        # The in-battle party screen lists mons in BATTLE order: once it has finished loading,
        # the game physically reorders gPlayerParty into that order (UpdatePartyToBattleOrder
        # in pokefirered party_menu.c — active mon first, the rest ascending), and restores it
        # on exit. So the ground truth for "which row is the target" is the party AS READ NOW,
        # after the screen settled — not the pre-open field order, and not gBattlePartyCurrentOrder
        # (applying that on top of the physical reorder double-counted and sent the cursor to the
        # FAINTED mon's row: live, every forced switch to the slot-2 mon failed). Match on a
        # signature, verify the cursor row's signature, and retry if the rows moved under us.
        def sig(q):
            return (q.species_id, q.personality, q.level, q.max_hp)
        target_sig = sig(mon)
        landed = False
        for _ in range(3):
            rows = self.reader.read_party()
            disp_slot = next((i for i, q in enumerate(rows) if sig(q) == target_sig), None)
            if disp_slot is None:
                disp_slot = self._battle_display_slot(slot)
            if not self._battle_party_cursor_to(disp_slot):
                continue
            rows = self.reader.read_party()
            cur = self.mgba.read8(Addr.PARTY_FIELD_SLOT)
            if cur < len(rows) and sig(rows[cur]) == target_sig:
                landed = True
                break
        if not landed:
            self._exit_battle_menus()
            return self._battle_ended_first("No switch was made") or f"Couldn't select {mon.species_name} in the party menu — try again."
        # Select the slot → SHIFT (default) → confirm. Self-verifying: press A until the
        # active battler's species becomes the target's (the send-out animation takes a
        # few frames), or bail out cleanly.
        for _ in range(10):
            if is_out():
                break
            if double and not forced and self.mgba.read32(Addr.GMAIN_CALLBACK2) == Addr.CB2_BATTLE:
                return self._double_chosen(f"A switch to {mon.species_name} is chosen", "", battler)      # it happens when the turn plays, after the other one's choice
            self.mgba.tap("A")
            self._wait_idle()
            self.mgba.tick(16)
        if not is_out():
            self._exit_battle_menus()
            return f"Couldn't switch to {mon.species_name} — try switch_pokemon again."
        self._own_switch = True
        if double:
            return f"Switched in {mon.species_name} (L{mon.level}). {self._battle_settle()}"
        # Advance the "come back! / go!" send-out text so the caller lands cleanly.
        for _ in range(6):
            if self._menu_ctrl() in (
                    Addr.CTRL_CHOOSE_ACTION, Addr.CTRL_CHOOSE_ACTION_ALT, Addr.CTRL_CHOOSE_MOVE, *Addr.SAFARI_MENU):
                break
            self._battle_press("A")
        free = " It was a FREE switch (Battle Style SHIFT): no turn was spent." if shift else ""
        done = f"Switched in {mon.species_name} (L{mon.level}). It's now your active Pokémon.{free}"
        if forced or shift:
            # The foe's next Pokémon is still to come out: the reply used to carry the fainted one ("foe Seaking 0/82").
            return f"{done} {self._battle_settle()}"
        # A switch costs the turn: play the foe's reply out before answering, or the next call meets it half-way (its Whirlwind had already dragged somebody else in).
        after = self._item_turn_summary()
        if self.reader.detect_context() == GameContext.IN_BATTLE and self.reader.read_active_battle_hp() and not is_out():
            now = SPECIES_NAMES.get(self.reader.read_active_battle_species(), "another Pokémon")
            return f"Switched in {mon.species_name} (L{mon.level}), but the foe sent it straight back (Whirlwind / Roar do that): {now} is out now.{after}"
        return done + after

    def _item_needs_replacement(self) -> str:
        """'' or the answer to use_item while the game is forcing a replacement: the Bag cannot open until someone is sent out."""
        from game.menu import _healthy_roster, forced_party_screen
        if not forced_party_screen(self.mgba, self.reader):
            return ""
        return ("No item was used: your Pokémon fainted, and the game wants a replacement before anything else. Call switch_pokemon('<name or slot>') first, "
                f"then use_item. Healthy: {_healthy_roster(self.reader)}.")

    def _use_item(self, item: str, move: str = "", target: str = "") -> str:
        """Use a Bag item on your ACTIVE Pokémon during battle — a Potion to heal, an
        Antidote/Paralyze Heal/etc. to cure status. Opens the Bag, switches to the Items
        pocket, navigates the list to the named item (via the live cursor), and uses it
        on the lead, confirming by the item being consumed / HP rising / status clearing.
        Using an item spends your turn. (Overworld item use isn't handled here.)"""
        from game.constants import Addr
        from game.state import GameContext
        from knowledge.shopping import ITEM_NAMES, item_label
        REVIVES = (24, 25)                              # Revive, Max Revive
        HEAL_ONLY_ITEMS = (13, 19, 20, 21, 22)          # Potion, Full Restore, Max / Hyper / Super Potion (Full Restore also cures: handled by status)
        if (forced := self._item_needs_replacement()):
            return forced
        if self.reader.detect_context() != GameContext.IN_BATTLE:
            return "use_item is for battles. (In the overworld, items apply automatically where needed.)"
        key = item.lower().strip().replace("é", "e")
        name2id = {v.lower().replace("é", "e"): k for k, v in ITEM_NAMES.items()}
        iid = name2id.get(key)
        if iid is None:
            hits = [k for n, k in name2id.items() if key and key in n]
            iid = hits[0] if len(hits) == 1 else None
        if iid is None:
            return f"Don't recognise the item '{item}'. Try e.g. Potion, Super Potion, Antidote."
        if self.nuzlocke and (refusal := self.nuzlocke.refuse_item(iid, in_battle=True)):
            return refusal
        pocket = self.reader.read_items_pocket()
        order = [i for i, _ in pocket]
        if iid not in order:
            have = ", ".join(item_label(i) for i in order) or "nothing usable"
            return f"No {ITEM_NAMES.get(iid, item)} in your Items pocket (you have: {have})."
        target_index = order.index(iid)
        before_qty = dict(pocket).get(iid, 0)
        # The item goes to the ACTIVE battler (the party menu's default row), which after a switch or a forced replacement is NOT
        # party[0]: judging success by the lead's HP reported "couldn't use it" — while the heal had landed — and kept pressing A.
        def active_mon():
            pk = self.reader.read_party()
            at = active_slot(self.reader, pk)
            return pk[at] if at is not None else (pk[0] if pk else None)

        def sig(q):
            return (q.species_id, q.personality, q.level, q.max_hp)
        # `target` names a party member that is not the one fighting (a Revive for a fainted one; a Potion for a hurt bench mon). A Revive with no target takes the first
        # fainted member: the default row is the ACTIVE battler, who is alive — the party screen then answers "it won't have any effect" however many times A is pressed.
        party0 = self.reader.read_party()
        tslot = None
        if target or iid in REVIVES:
            tslot, why = self._pick_party(target, party0) if target else (next((i for i, q in enumerate(party0) if q.current_hp == 0), None), "")
            if tslot is None:
                return why or "Nobody has fainted — a Revive only works on a fainted Pokémon."
            if iid in REVIVES and party0[tslot].current_hp > 0:
                return f"{party0[tslot].species_name} has not fainted — a Revive only works on a fainted Pokémon."
            if iid in HEAL_ONLY_ITEMS and party0[tslot].current_hp == 0:
                return f"{party0[tslot].species_name} has fainted — a {ITEM_NAMES.get(iid, item)} cannot heal it; a Revive brings it back."
            if iid in HEAL_ONLY_ITEMS and party0[tslot].current_hp >= party0[tslot].max_hp and not (iid == 19 and party0[tslot].status not in ("healthy", "", None)):
                return f"{party0[tslot].species_name} is already at full HP — the {ITEM_NAMES.get(iid, item)} would do nothing."
        tmon = party0[tslot] if tslot is not None else None
        if tmon is not None and tslot == active_slot(self.reader, party0):
            tslot = None                                         # the one fighting is the default row: no cursor move needed
        mon0 = active_mon() if tslot is None else tmon
        before_hp = self.reader.read_active_battle_hp() if tslot is None else tmon.current_hp
        before_status = mon0.status if mon0 else "healthy"
        if tslot is None and mon0 and mon0.max_hp and before_hp >= mon0.max_hp and before_status == "healthy" and iid in HEAL_ONLY_ITEMS and iid not in REVIVES:
            return f"{mon0.species_name or 'Your active Pokémon'} is already at full HP ({before_hp}/{mon0.max_hp}) — the {ITEM_NAMES.get(iid, item)} would do nothing."
        from knowledge.pp_items import ONE_MOVE, PP_ITEMS, move_deficits, pick_move
        if iid in PP_ITEMS and mon0 is not None and not any(move_deficits(mon0)):
            return f"{mon0.species_name or 'Your active Pokémon'} has full PP on every move — the {ITEM_NAMES.get(iid, item)} would do nothing."
        if not self._open_battle_bag():
            return (self._item_needs_replacement() or self._battle_ended_first("No item was used")
                    or "Couldn't open the Bag in battle — try use_item again.")
        self._wait_idle()
        self.mgba.tick(12)
        SD = Addr.BAG_MENU_STATE
        for _ in range(8):                       # Left cycles Balls→Key Items→Items
            if self.mgba.read16(SD + Addr.BAG_POCKET_OFF) == Addr.BAG_POCKET_ITEMS:
                break
            self.mgba.tap("Left")
            self._wait_idle()
            self.mgba.tick(8)
        if self.mgba.read16(SD + Addr.BAG_POCKET_OFF) != Addr.BAG_POCKET_ITEMS:
            self._exit_battle_menus()
            return "Couldn't reach the Items pocket — try use_item again."
        for _ in range(len(order) + 16):         # walk the list cursor to the item (one row a press, the pocket holds 42; the spare presses are for ones the game drops)
            cur = self.mgba.read8(Addr.BAG_LIST_CURSOR) + self.mgba.read8(Addr.BAG_LIST_SCROLL)
            if cur == target_index:
                break
            self.mgba.tap("Down" if cur < target_index else "Up")
            self._wait_idle()
            self.mgba.tick(6)
        if self.mgba.read8(Addr.BAG_LIST_CURSOR) + self.mgba.read8(Addr.BAG_LIST_SCROLL) != target_index:
            self._exit_battle_menus()
            return f"Couldn't select {ITEM_NAMES.get(iid, item)} in the bag — try again."

        def target_now():
            if tslot is None:
                return active_mon()
            return next((q for q in self.reader.read_party() if sig(q) == sig(tmon)), None)

        def used() -> bool:
            p = target_now()
            qty = dict(self.reader.read_items_pocket()).get(iid, 0)
            hp = self.reader.read_active_battle_hp() if tslot is None else (p.current_hp if p else before_hp)
            return (qty < before_qty) or hp > before_hp or (
                p is not None and before_status != "healthy" and p.status == "healthy")

        def aim_at_target() -> bool:
            """The item's party screen: put the cursor on the named member (rows are in BATTLE order — match the row by signature, as switch_pokemon does)."""
            self._wait_idle()
            self.mgba.tick(30)
            for _ in range(3):
                rows = self.reader.read_party()
                disp = next((i for i, q in enumerate(rows) if sig(q) == sig(tmon)), None)
                if disp is not None and self._battle_party_cursor_to(disp):
                    cur = self.mgba.read8(Addr.PARTY_FIELD_SLOT)
                    rows = self.reader.read_party()
                    if cur < len(rows) and sig(rows[cur]) == sig(tmon):
                        return True
            return False

        # Select → USE (default) → party menu (lead is the default slot) → confirm text.
        # Self-verifying A presses: a dropped input in the chain just costs another press
        # instead of stranding us, and we stop the instant the item takes effect.
        aimed = tslot is None
        for tries in range(16):
            if used():
                break
            if not aimed and self.mgba.read32(Addr.GMAIN_CALLBACK2) == Addr.CB2_PARTY_MENU:
                if not aim_at_target():
                    self._exit_battle_menus()
                    return f"Couldn't point the party screen at {tmon.species_name} — try use_item again."
                aimed = True
            if iid in ONE_MOVE and tries == 5:
                # An Ether asks "Restore which move?": after the first A picked the Pokémon a small list opens (cursor on move 1) — Down to the wanted move, then the A below picks it.
                self._wait_idle()
                self.mgba.tick(40)
                self._pp_move_cursor_to(pick_move(mon0, move))
            self.mgba.tap("A")
            self._wait_idle()
            self.mgba.tick(12)
        self._exit_battle_menus()
        if not used():
            return f"Couldn't use the {ITEM_NAMES.get(iid, item)} — you're back in the battle; try again."
        p = target_now() or active_mon()
        now_hp = self.reader.read_active_battle_hp() if tslot is None else p.current_hp
        gained = now_hp - before_hp
        after = self._item_turn_summary()
        if iid in REVIVES:
            return f"Used {ITEM_NAMES.get(iid, item)} — {p.species_name} is back on its feet ({now_hp}/{p.max_hp}); it costs your turn, and it stays on the bench until you switch it in.{after}"
        if gained > 0:
            return f"Used {ITEM_NAMES.get(iid, item)} — {p.species_name or 'lead'} healed +{gained} HP ({now_hp}/{p.max_hp}).{after}"
        if before_status != "healthy" and p.status == "healthy":
            return f"Used {ITEM_NAMES.get(iid, item)} — cured {p.species_name or 'lead'}'s {before_status}.{after}"
        if iid in PP_ITEMS:
            return f"Used {ITEM_NAMES.get(iid, item)} — {p.species_name or 'lead'}'s PP restored ({'one move' if iid in ONE_MOVE else 'every move'}). Using it cost your turn.{after}"
        from knowledge.bag import BATTLE_BOOSTERS
        if iid in BATTLE_BOOSTERS:
            return f"Used {BATTLE_BOOSTERS[iid][0]} — {BATTLE_BOOSTERS[iid][1]} for {p.species_name or 'your active Pokémon'}.{after}"
        return f"Used {ITEM_NAMES.get(iid, item)}.{after}"

    def _exit_battle_menus(self) -> None:
        """Back out of any Bag / context / prompt menu until we're on solid ground
        (IN_BATTLE or OVERWORLD), so a catch attempt never strands the agent. Settles
        before each press (menu inputs drop mid-animation) and tries B then A."""
        from game.state import GameContext
        for _ in range(14):
            if self.reader.detect_context() in (GameContext.IN_BATTLE, GameContext.OVERWORLD):
                return
            self._wait_idle()
            self.mgba.tap("B")
            self.mgba.tick(8)
            if self.reader.detect_context() in (GameContext.IN_BATTLE, GameContext.OVERWORLD):
                return
            from game.constants import Addr
            if self.mgba.read32(Addr.GMAIN_CALLBACK2) in Addr.FULLSCREEN_MENU_CB2:
                continue                      # never press A inside a full-screen menu (it selects)
            self.mgba.tap("A")
            self.mgba.tick(8)

    def _battle_ctx(self) -> dict:
        """What move_score needs to know about the live fight: levels, the foe's sleep / HP, our HP fraction.
        Best effort — any read that fails is simply left out (the scorer falls back to its table estimates)."""
        ctx: dict = {}
        try:
            party = self.reader.read_party()
            at = active_slot(self.reader, party)
            mine = party[at] if at is not None else (party[0] if party else None)
            if mine is not None:
                ctx["user_level"] = mine.level
                if mine.max_hp:
                    ctx["user_hp_frac"] = mine.current_hp / mine.max_hp
                from knowledge.mon_quality import hidden_power
                hp = hidden_power(mine.ivs)
                if hp:
                    ctx["hidden_power"] = hp
            foe = self.reader.read_enemy_lead()
            if foe is not None:
                ctx["foe_level"] = foe.level
                ctx["foe_hp"] = foe.current_hp
                ctx["foe_asleep"] = "asleep" in (foe.status or "")
        except Exception:
            log_once("battle._battle_ctx", "battle._battle_ctx: tolerated failure (continuing with a default)")
            pass
        return ctx

    @staticmethod
    def _best_damaging_move(move_names, pp, attacker_types=(), defender_types=(), ctx=None) -> str | None:
        """From parallel (move_names, pp) lists, the best damaging move that still has PP, ranked by
        knowledge.move_semantics.move_score: power × accuracy × STAB × type effectiveness, with the moves that
        can't work right now (Dream Eater on an awake foe, one-hit KOs, Focus Punch, counters) at zero and
        two-turn / recharge moves at half. `ctx` (see _battle_ctx) adds levels, sleep and HP. None when no
        damaging move with PP can hurt the foe (all out of PP, only status moves, or all immune) — NEVER a status
        move. Empty slots (name "") are skipped, so a mon with <4 moves is safe."""
        from knowledge.leafgreen_data import SUICIDE_MOVES
        from knowledge.move_semantics import move_score
        best, best_score = None, 0.0
        for name, p in zip(move_names, pp):
            if not name or p <= 0:
                continue
            if name in SUICIDE_MOVES:      # Self-Destruct/Explosion faint the user: no XP, a lost teammate
                continue
            score = move_score(name, attacker_types, defender_types, **(ctx or {}))
            if score > best_score:
                best, best_score = name, score
        # No fallback to a status move: a mon whose attacks are out of PP (or immune) that keeps
        # using Growl/Harden never ends the fight (the 2026-11-13 zero-PP loop). None tells the caller
        # to switch / flee / Struggle instead (see _no_attack_turn).
        return best

    def _battle_types(self) -> tuple[tuple, tuple]:
        """(attacker_types, defender_types) for the active battle, () when unknown."""
        from game.constants import SPECIES_NAMES
        from knowledge.leafgreen_data import POKEMON_TYPES
        try:
            me = SPECIES_NAMES.get(self.reader.read_active_battle_species(), "")
            en = self.reader.read_enemy_lead()
            foe = (en.species_name or "") if en else ""
        except Exception:
            log_once("battle._battle_types", "battle._battle_types: tolerated failure (continuing with a default)")
            return (), ()
        return (POKEMON_TYPES.get(me.upper().strip(), ()),
                POKEMON_TYPES.get(foe.upper().strip(), ()))

    _POTION_HP_FLOOR = 0.35          # heal mid-fight below this fraction of max HP
    _POTIONS_PER_BATTLE = 3
    # (item id, name) cheapest first; heals 20 / 50 / 200 HP.
    _POTIONS = ((13, "Potion"), (22, "Super Potion"), (21, "Hyper Potion"))

    def _maybe_heal_mid_fight(self, used: list) -> bool:
        """Drink a Potion when the ACTIVE battler is low, instead of auto-fighting it down to
        a faint (a grind used to pause at 3% HP — one hit from losing the mon). Capped per
        battle, cheapest potion first. Returns True if it spent the turn on an item."""
        from game.constants import Addr
        if len(used) >= self._POTIONS_PER_BATTLE or (self.nuzlocke and not self.nuzlocke.options.battle_items):
            return False
        hp = self.reader.read_active_battle_hp()
        mx = self.mgba.read16(Addr.BATTLE_MON0_SPECIES + Addr.BATTLE_MON_SIZE * self._our() + 0x2C)
        if not mx or hp <= 0 or hp / mx >= self._POTION_HP_FLOOR:
            return False
        # Cross-check against the party data: a stale/odd battle struct must not make us drink a Potion
        # on a full-HP mon ("It won't have any effect" strands the party screen).
        party = self.reader.read_party()
        at = active_slot(self.reader, party)
        mine = party[at] if at is not None else None
        if mine is None or mine.max_hp == 0 or mine.current_hp / mine.max_hp >= self._POTION_HP_FLOOR:
            return False
        have = dict(self.reader.read_items_pocket())
        for iid, name in self._POTIONS:
            if have.get(iid, 0) > 0:
                out = self._use_item(name)
                used.append(name)
                return out.startswith("Used")
        return False

    def _wild_shiny(self):
        """The shiny wild Pokémon we are facing, or None (also None when the reader can't tell)."""
        try:
            return self.reader.read_wild_shiny()
        except Exception:
            return None

    def _wild_roamer(self) -> bool:
        """The roaming legendary beast is the foe (False when the flags can't be read)."""
        from game.constants import Addr
        try:
            flags = self.mgba.read32(Addr.BATTLE_TYPE_FLAGS)
            return bool(flags & Addr.BATTLE_TYPE_ROAMER) and not flags & Addr.BATTLE_TYPE_TRAINER
        except Exception:
            return False

    def _protected_wild(self) -> bool:
        """No code fights or flees these, like a shiny: the roaming beast (one faint and it is gone) and, in a Nuzlocke, a wild Pokémon that may be caught."""
        return self._wild_roamer() or (bool(self.nuzlocke) and self.nuzlocke.protected_encounter())

    def _nuzlocke_dead(self, mon) -> bool:
        return bool(self.nuzlocke) and self.nuzlocke.is_dead(mon)

    _AUTO_ACCURACY_FLOOR = -3        # three stages down (a Sand Attack each): moves land half as often, or less

    def _hand_back_reason(self) -> str:
        """Why automatic fighting stops here and leaves the battle to the model ('' = carry on): our battler's accuracy is badly lowered. A watched run's autopilot kept a 4 HP
        Jigglypuff at accuracy -6 missing with Rollout until the watchdog stopped grind; switching out restores it, and that is the model's call."""
        from game.constants import Addr
        from game.state import GameContext
        try:
            if self.reader.detect_context() != GameContext.IN_BATTLE or self.mgba.read32(Addr.BATTLE_MAIN_FUNC) != Addr.BATTLE_MAIN_ACTION_SELECT:
                return ""                # only at a turn: until ours is sent out, the stages are still the last battle's
            if self.reader.read_stat_stages(self._our()).get("accuracy", 0) > self._AUTO_ACCURACY_FLOOR:
                return ""
            wild = not self.mgba.read32(Addr.BATTLE_TYPE_FLAGS) & Addr.BATTLE_TYPE_TRAINER
            who = self._on_field_label(self.reader.read_party())
        except Exception:
            log_once("battle._hand_back_reason", "battle._hand_back_reason: tolerated failure (automatic fighting carries on)")
            return ""
        return (f"Automatic fighting stopped: accuracy is badly lowered for {who}, so its moves keep missing. switch_pokemon restores it"
                + (", or flee_battle()." if wild else "."))

    def _foe_items_watch(self) -> tuple | None:
        """What the foe's trainer still holds, read before a tool runs (the trainer picks the turn's item before we pick our move). None outside a trainer battle."""
        from game.constants import Addr
        try:
            if not self._battle_is_on() or not self.mgba.read32(Addr.BATTLE_TYPE_FLAGS) & Addr.BATTLE_TYPE_TRAINER:
                self._foe_items_seen = None
                return None
            who = tuple(m.personality for m in self.reader.read_enemy_party())
            items = tuple(self.reader.read_foe_trainer_items())
        except Exception:
            log_once("battle._foe_items_watch", "battle._foe_items_watch: tolerated failure (a trainer's item will not be reported)")
            return None
        seen = self._foe_items_seen
        if seen is None or seen[0] != who or Counter(items) - Counter(seen[1]):      # another battle (a rematch brings the items back)
            self._foe_items_seen = (who, items)
        return items

    def _foe_item_note(self, name: str, result: str, held: tuple) -> str:
        """The game prints a trainer's item in a text box we press through, and the model only saw the foe's HP go up: say what was used, after a call that played a turn.

        `held` is what _foe_items_watch read BEFORE the tool ran, and that is the list to judge by: the trainer takes the item off it when the turn BEGINS to be chosen,
        so what has gone by then is used in the turn this call plays. Read after the call, the list already misses the NEXT turn's item (a watched run was told of a
        Hyper Potion a turn early, and nothing on the turn it healed)."""
        from knowledge.shopping import ITEM_NAMES, item_label
        if (name not in ("use_move", "use_item", "switch_pokemon") or not result.startswith(("Used ", "Switched in", "Your lead fainted"))
                or "It was a FREE switch" in result or self._foe_items_seen is None):
            return ""
        used = Counter(self._foe_items_seen[1]) - Counter(held)
        if not used:
            return ""
        self._foe_items_seen = (self._foe_items_seen[0], held)
        what = " and ".join(f"a {ITEM_NAMES.get(i, item_label(i))}" for i in used.elements())
        return f" ⚠ The foe's trainer used {what} in that turn: HP or a status the foe got back is from it."

    def _battle_is_on(self) -> bool:
        """A battle is up, whatever screen it shows: the party screen the game forces after a faint reads as a menu."""
        from game.state import GameContext
        return self.reader.detect_context() == GameContext.IN_BATTLE or self._forced_replacement()

    def _autopilot_unfinished(self) -> bool:
        """Right after an _auto_fight: has the battle NOT ended? The game's outcome byte stays 0 until it does (a run took a rival fight that stopped on another screen for
        a win, and started a trip to heal in the middle of it). Meaningless unless a battle was just on: the byte also reads 0 before the first one."""
        from game.constants import Addr
        from game.state import GameContext
        return self.reader.detect_context() == GameContext.IN_BATTLE or self.mgba.read8(Addr.BATTLE_OUTCOME) == 0

    def _auto_fight(self) -> None:
        """Fight the current battle with the best damaging move each turn — to the end, unless it has to be handed back (_hand_back_reason)."""
        from game.constants import Addr
        from game.state import GameContext
        from knowledge.one_shot import is_one_shot
        foe = self.reader.read_enemy_lead() if self.reader.detect_context() == GameContext.IN_BATTLE else None
        if foe and foe.max_hp and foe.current_hp > 0 and is_one_shot(foe.species_id, self.reader.read_current_map()) \
                and not self.mgba.read32(Addr.BATTLE_TYPE_FLAGS) & Addr.BATTLE_TYPE_TRAINER:
            return                             # a Snorlax / a legend: the autopilot would knock it out — leave it to the model (callers hand a battle that is still on to it)
        if foe and self._protected_wild():
            return                             # a Nuzlocke's catchable encounter: same
        if foe and self._wild_shiny():
            return                             # a SHINY: same — it must be caught, never knocked out (a watched run ice-beamed one)
        potions_used: list = []
        for _ in range(48 if self._double() else 24):          # (a double battle: two choices a turn)
            if self._send_next_mon():          # lead fainted: the game forces a replacement
                continue
            if self.reader.detect_context() == GameContext.IN_BATTLE \
                    and self._maybe_heal_mid_fight(potions_used):
                continue
            if self._maybe_drive_learn():      # a KO offered a level-up move
                continue
            if self.reader.detect_context() != GameContext.IN_BATTLE or self._hand_back_reason():
                break
            # Pick from the ACTIVE battler's moves (gBattleMons[0]), not the lead — the
            # mon fighting may be a switched-in / sent-out teammate with a different set.
            _ids, names, pp, _dslot, _dturns = self._active_moves_view()
            atk, dfn = self._battle_types()
            mv = self._best_damaging_move(names, pp, atk, dfn, self._battle_ctx())
            if mv:
                self._use_move(mv)
            else:
                self._no_attack_turn()    # PP gone / status-only: Struggle, switch, or flee — never spam Growl
        self._settle_evolution()   # let a level-up evolution play out (A, never B)
