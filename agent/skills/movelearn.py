"""Level-up move-learn driver: frame-stepped, never cripples the moveset.
See agent.lm_studio_client.AgentClient (which inherits MoveLearnMixin)."""


class MoveLearnMixin:
    # Arming (see _maybe_drive_learn): a move-learn prompt only follows a level-up,
    # but gMoveToLearn LINGERS after one (a declined move stays "offered" forever).
    # We arm on a level-up edge (anyone's) and disarm after driving, so the driver never
    # re-engages on the stale value mid-battle (which starved use_move of a clean
    # move menu during Brock's Onix and forfeited the gym).
    # The last move-offer id we already resolved (declined/accepted). gMoveToLearn
    # AND learnMoveState both LINGER after a decline, so _delete_box_live() keeps
    # reading a phantom box every turn — which made use_move re-decline the same
    # move instead of attacking, looping the whole battle. We refuse to re-drive an
    # offer whose id we've already handled until it actually clears.
    # True while we're inside a battle whose lingering-offer baseline we've already taken.


    # ── Level-up move learning (frame-stepped driver: never cripple the moveset) ──
    def _learner(self):
        """(party slot, PokemonStatus) of the Pokémon being given Exp right now — the one a level-up's move is offered to — or (None, None). NOT simply the lead: a
        switched-in Pokémon or an Exp. Share holder levels up from any slot, and judging its offer by the lead's moves deleted Pikachu's Thunderbolt for Quick Attack."""
        slot = self.reader.read_exp_getter()
        party = self.reader.read_party() if slot is not None else []
        return (slot, party[slot]) if slot is not None and slot < len(party) else (None, None)

    def _offer(self) -> tuple:
        """(learner's party slot, offered move id): changes when the game moves on to another move OR another Pokémon."""
        return self._learner()[0], self._offered_move()

    def _offered_move(self) -> int:
        """The move id a level-up is offering the learner right now, or 0. gMoveToLearn
        is only meaningful while a delete box is genuinely live — a valid id the learner
        does not already know (it goes stale between prompts, holding the last one)."""
        from game.constants import Addr
        ml = self.mgba.read16(Addr.MOVE_TO_LEARN)
        if not (1 <= ml <= 559):
            return 0
        _slot, mon = self._learner()
        if mon is None:
            return 0
        ids = mon.move_ids
        return ml if (len(ids) == 4 and all(1 <= i <= 559 for i in ids) and ml not in ids) else 0

    def _move_to_learn(self) -> int:
        """gMoveToLearn as the game holds it, whoever it was offered to: it LINGERS after the prompt, so this is what "already handled" is remembered by."""
        from game.constants import Addr
        ml = self.mgba.read16(Addr.MOVE_TO_LEARN)
        return ml if 1 <= ml <= 559 else 0

    def _learn_prompt_running(self) -> bool:
        """The battle script is in the "is trying to learn X" texts or on the delete box: a real prompt, never a lingering value."""
        from game.constants import Addr
        return Addr.SCRIPT_LEARN_START <= self.mgba.read32(Addr.BATTLE_SCRIPT_PTR) <= Addr.SCRIPT_LEARN_DELETE

    def _delete_box_live(self) -> bool:
        """True iff a 'Delete a move to make room?' box is up and WAITING for input
        (learnMoveState == 1 during a battle, offering a genuinely new move). Because
        the driver advances text in small steps and checks this before every A, it
        catches the box at state 1 and never mashes it to YES (state 2)."""
        from game.constants import Addr
        return (self.mgba.read8(Addr.LEARN_MOVE_STATE) == 1
                and self.mgba.read32(Addr.GMAIN_CALLBACK2) == Addr.CB2_BATTLE
                and self.mgba.read32(Addr.BATTLE_SCRIPT_PTR) == Addr.SCRIPT_LEARN_DELETE      # the script is WAITING on this box (lms alone lingers)
                and self._offered_move() != 0)

    def _learn_would_accept(self) -> bool:
        """Would the forget policy learn the offered move (True) or decline it (False)?"""
        _slot, mon = self._learner()
        return self._slot_to_forget(mon, self._offered_move()) is not None

    @staticmethod
    def _slot_to_forget(mon, move_id: int) -> int | None:
        """The move slot (0-3) of `mon` that move `move_id` should go over, or None to keep the four it has (knowledge.movelearn)."""
        from knowledge.movelearn import choose_move_to_forget
        from knowledge.leafgreen_data import POKEMON_TYPES
        from game.constants import MOVE_NAMES
        if mon is None or len(mon.move_names) != 4:
            return None
        own = POKEMON_TYPES.get((mon.species_name or "").upper().strip(), ())
        return choose_move_to_forget(list(mon.move_names), MOVE_NAMES.get(move_id, ""), own)

    # ── the same question outside a battle: after a Rare Candy (party screen) and in an evolution scene ──
    def _offer_plan(self, slot: int) -> int | None:
        """The move slot to give up for the move now offered to party `slot` (None: decline), remembering the offer so that _offer_notes can say how it ended."""
        from game.constants import Addr
        move = self.mgba.read16(Addr.MOVE_TO_LEARN)
        party = self.reader.read_party()
        mon = party[slot] if slot < len(party) else None
        if mon is not None and (slot, move) not in [o[:2] for o in self._field_offers]:
            self._field_offers.append((slot, move, tuple(mon.move_names)))
        return self._slot_to_forget(mon, move)

    def _offer_notes(self) -> list[str]:
        """What became of the moves offered since the last call, read back from the party (and logged)."""
        from agent import events
        from game.constants import MOVE_NAMES
        notes, party = [], self.reader.read_party()
        for slot, move, before in self._field_offers:
            if slot >= len(party):
                continue
            who, new, now = party[slot].species_name or f"slot {slot + 1}", MOVE_NAMES.get(move, f"move {move}"), party[slot].move_names
            gone = [m for m in before if m and m not in now]
            notes.append(f"{who} learned {new} (forgot {', '.join(gone) or 'nothing'})" if new in now
                         else f"{who} was offered {new} and kept its moves instead ({', '.join(m for m in now if m)})")
        self._field_offers = []
        for note in notes:
            events.emit("note", note, log=False)
        return notes

    def _forget_on_summary(self, idx: int) -> None:
        """On the way to the "which move?" screen, or on it: put the cursor on move `idx` and press A; B (keep them all) if the cursor will not go there."""
        from game.constants import Addr
        for _ in range(60):
            cb2 = self.mgba.read32(Addr.GMAIN_CALLBACK2)
            if cb2 == Addr.SUMMARY_CB2:
                break
            if cb2 == Addr.CB2_PARTY_MENU:
                self.mgba.tap("A")                       # "Which move should be forgotten?" waits for a key there
            self.mgba.tick(10)
        else:
            return
        self.mgba.tick(70)
        self.mgba.tap("Down")                            # the cursor variable is the last visit's until a key moves it (see deleter.py)
        self.mgba.tick(16)
        self.mgba.tap("Up")
        self.mgba.tick(16)
        for _ in range(10):
            cur = self.mgba.read8(Addr.SUMMARY_MOVE_CURSOR)
            if cur == idx:
                break
            self.mgba.tap("Down" if cur < idx else "Up")
            self.mgba.tick(16)
        self.mgba.tap("A" if self.mgba.read8(Addr.SUMMARY_MOVE_CURSOR) == idx else "B")
        for _ in range(60):
            if self.mgba.read32(Addr.GMAIN_CALLBACK2) in (Addr.CB2_PARTY_MENU, Addr.CB2_EVOLUTION):
                return
            self.mgba.tick(10)

    def _finish_party_screen(self, slot: int) -> None:
        """An item was used on party `slot`: see its texts, level-up boxes, new moves and evolution through until the party screen has closed. The question about a new move goes round in
        circles under B alone ("Stop trying to teach it?" — no — "Should a move be deleted?"), and the screen cannot be left while it is open."""
        from game.constants import Addr
        from game.memory_reader import active_task_funcs
        away = 0
        for _ in range(200):
            cb2 = self.mgba.read32(Addr.GMAIN_CALLBACK2)
            if self._in_evolution_scene():
                self._finish_evolution()
                away = 0
                continue
            if cb2 != Addr.CB2_PARTY_MENU:               # closing, or loading the evolution: B there would cancel it
                away += 1
                if away > 12:
                    return
                self.mgba.tick(10)
                continue
            away = 0
            tasks = active_task_funcs(self.mgba)
            if Addr.PARTY_LEARN_ASK in tasks:
                idx = self._offer_plan(slot)
                self.mgba.tap("B" if idx is None else "A")
                if idx is not None:
                    self._forget_on_summary(idx)
            elif Addr.PARTY_LEARN_STOP in tasks:
                self.mgba.tap("A" if self._offer_plan(slot) is None else "B")
            else:
                self.mgba.tap("B")
            self.mgba.tick(20)

    def _resolve_move_learn(self) -> str | None:
        """At a LIVE delete box, apply the value-based forget policy (knowledge.movelearn): learn the new move
        when it clearly beats the cheapest move we may forget, navigating the KNOWN MOVES summary to ANY slot
        (it used to accept only slot 0 and decline everything else — why SolarBeam / Razor Leaf kept being
        refused). Otherwise decline. Returns a short note, which names the Pokémon and is read back from its moves."""
        from game.constants import MOVE_NAMES
        idx, mon = self._learner()
        self._offer_learner = idx
        if mon is None:
            return "the move-learn prompt has no learner — left alone"
        cur, who = list(mon.move_names), mon.nickname or mon.species_name or f"slot {idx + 1}"
        ml = self._offered_move()
        new_name = MOVE_NAMES.get(ml, f"move {ml}")
        slot = self._slot_to_forget(mon, ml)
        if slot is None:
            self._decline_at_box()
            return f"{who} declined {new_name} (not better than what it already knows)"
        if self._accept_forget_slot(slot):
            return f"{who} learned {new_name} (forgot {cur[slot]})"
        return f"{who} didn't learn {new_name}: couldn't put it over {cur[slot]}"

    def _decline_at_box(self) -> None:
        """Decline the learn from a live delete box, per the decomp flow (verified
        live): B at the 'Delete a move?' box (cursor default YES) → learnMoveState 4 →
        a 'Stop learning X?' message → the 'Give up learning?' box (learnMoveState back
        to 1, cursor default YES) where A confirms the decline.

        KEY subtlety (decomp Cmd_yesnoboxstoplearningmove): confirming the give-up box
        with A advances the battle-script pointer but does NOT change learnMoveState —
        lms lingers at 1. So we cannot gate the give-up A on "lms leaves 1" (it never
        does); that over-presses A straight into the NEXT move's delete box and accepts
        it. Instead gate on the OFFERED move changing (the script has moved on to the
        next level-up move, or the battle ended) and stop the instant it does."""
        from game.constants import Addr
        from game.state import GameContext
        LMS = Addr.LEARN_MOVE_STATE
        off0 = self._offer()
        # Phase 1 — reach and decline the REAL delete box by mashing B until lms==4.
        # This is the robust part: B advances text and, at the delete box, declines it
        # (→ lms 4); on a lingering lms==1 (left over from a previous move's give-up box,
        # which never resets lms) B does nothing. Because we never press A here, there
        # is zero risk of accidentally ACCEPTING a box while walking through the stale
        # state to the real one.
        for _ in range(50):
            if self.mgba.read8(LMS) == 4:
                break
            if self._offer() != off0 or self.reader.detect_context() == GameContext.OVERWORLD:
                return
            self._wait_idle()
            self.mgba.tap("B")
            self.mgba.tick(3)
        # Phase 2 — confirm the give-up. From lms==4 the script prints "Stop learning
        # X?" then shows the give-up box (cursor default YES) where A declines. A also
        # just advances the surrounding text, and confirming the give-up does NOT change
        # lms (it advances the script pointer), so we gate on the OFFER changing
        # (next level-up move, or the next Pokémon's turn for Exp) / battle end — and stop the instant it does, so A never
        # bleeds into the next move's delete box (which would accept it).
        for _ in range(20):
            if self._offer() != off0 or self.reader.detect_context() == GameContext.OVERWORLD:
                return
            self._wait_idle()
            self.mgba.tap("A")
            for _ in range(8):
                self.mgba.tick(1)
                if self._offer() != off0 or self.reader.detect_context() == GameContext.OVERWORLD:
                    return

    def _accept_forget_slot(self, slot: int) -> bool:
        """Accept the learn and forget move `slot` (0-3): A at the delete box → the KNOWN MOVES summary opens with
        the cursor on move 1 → steer the cursor to `slot` (read back from SUMMARY_MOVE_CURSOR: the first press
        after the fade-in is often swallowed, so it is verified, never counted) → A. True once the learner's moves
        hold the new one; False if they don't, or (after backing out with B + 'stop learning?' YES) if the cursor
        can't be placed."""
        from game.constants import Addr
        learner, offered = self._offer()              # read now: both move on once the prompt is answered
        for _ in range(8):                            # accept the delete box → lms 2 (A only while the script is really waiting on it)
            self._wait_idle()
            if self.mgba.read8(Addr.LEARN_MOVE_STATE) != 1 or self.mgba.read32(Addr.BATTLE_SCRIPT_PTR) != Addr.SCRIPT_LEARN_DELETE:
                break
            self.mgba.tap("A")
            for _ in range(8):
                self.mgba.tick(1)
                if self.mgba.read8(Addr.LEARN_MOVE_STATE) != 1:
                    break
        for _ in range(40):                           # wait for the summary (callback2 leaves the battle main)
            if self.mgba.read32(Addr.GMAIN_CALLBACK2) != Addr.CB2_BATTLE:
                break
            self._wait_idle()
            self.mgba.tick(4)
        if self.mgba.read32(Addr.GMAIN_CALLBACK2) == Addr.CB2_BATTLE:
            return False                              # the summary never opened (the box was not there): press nothing else into the battle menu
        self.mgba.tick(40)                            # settle the fade-in (input ignored mid-fade)
        for _ in range(14):
            cur = self.mgba.read8(Addr.SUMMARY_MOVE_CURSOR)
            if cur == slot:
                break
            self.mgba.hold("Down" if cur < slot else "Up", 6)
            self.mgba.tick(30)
        if self.mgba.read8(Addr.SUMMARY_MOVE_CURSOR) != slot:
            self.mgba.tap("B")                        # back out: "Stop learning?" → YES keeps the old moves
            for _ in range(30):                       # A only once the script is on that box
                self.mgba.tick(4)
                if self.mgba.read32(Addr.BATTLE_SCRIPT_PTR) == Addr.SCRIPT_LEARN_GIVEUP and self.mgba.read8(Addr.LEARN_MOVE_STATE) == 1:
                    self._wait_idle()
                    self.mgba.tap("A")
                    self.mgba.tick(30)
                    break
            return False
        # A selects the move; then advance the "1, 2 and… Poof! forgot X / learned Y" text until the new move is
        # actually in the moveset (the party struct updates only when that text finishes).
        for _ in range(30):
            party = self.reader.read_party()
            if offered and learner is not None and learner < len(party) and offered in party[learner].move_ids:
                return True
            self._wait_idle()
            self.mgba.tap("A")
            self.mgba.tick(8)
        return False

    def _maybe_drive_learn(self) -> str | None:
        """If a level-up is offering a party member a new move, take over and drive the whole
        move-learn flow carefully per policy. Returns a note if it did, else None. Cheap
        no-op on a normal turn. This is the single entry point; it's called wherever a
        battle would otherwise press A into the box.

        Gating: gMoveToLearn is set ~16 frames BEFORE the interactive delete box (good
        for early, un-mashed detection) but it also LINGERS afterward — a DECLINED move
        stays "offered" for the rest of the battle. Detecting on that alone made the
        driver re-engage every turn of Brock's Onix and starve use_move of a move menu
        (it forfeited the gym at 0 badges). Since a move-learn only ever follows a
        level-up, we ARM on a level-up edge and DISARM once we've driven the offer,
        so a stale gMoveToLearn can't re-trigger mid-battle. As a safety net we also
        engage when a delete box is live RIGHT NOW (learnMoveState == 1). BUT that state
        ALSO lingers after a decline (the 'give up learning?' confirm advances the script
        without resetting it), so _delete_box_live() reads a phantom box every subsequent
        turn — which looped use_move on 'declined X' instead of attacking for a whole
        trainer gauntlet. Guard: never re-drive an offer we've already resolved until
        it clears (a genuinely new one has a different gMoveToLearn id, or another learner)."""
        from game.state import GameContext
        party = self.reader.read_party()
        # Level-up edge, tracked per SPECIES rather than "party[0]": a switch (or the party
        # screen's physical reorder) changes which mon is first, and Pikachu L5 -> Ivysaur L18
        # read as a lead "level-up". That armed the driver on a stale gMoveToLearn and it spun
        # on 'declined Sleep Powder' through a whole forced-switch sequence (live, 2026-11-13).
        levels: dict[int, int] = {}
        for q in party:
            levels[q.species_id] = levels.get(q.species_id, 0) + q.level
        if self._levels_seen is not None and any(
                lv > self._levels_seen.get(sp, lv) for sp, lv in levels.items()):
            self._learn_armed = True     # a level-up just happened → a learn may be pending
        self._levels_seen = levels
        # Entering a battle: gMoveToLearn AND learnMoveState linger from a PREVIOUS battle
        # (or from a loaded save state / a restarted process, where our in-Python
        # _offer_resolved memory is gone). That stale pair reads as a live delete box on
        # turn 1 and sent the driver mashing B/A into the opening of the Brock fight,
        # forfeiting it. A genuine offer can only appear AFTER a level-up inside this
        # battle, so whatever is lingering at battle start is already resolved.
        in_battle = self.reader.detect_context() == GameContext.IN_BATTLE
        if in_battle and not self._learn_in_battle:
            self._learn_in_battle = True
            self._offer_learner = None
            if not self._learn_armed:
                self._offer_resolved = self._move_to_learn()
        elif not in_battle:
            self._learn_in_battle = False
        if self._move_to_learn() == 0:
            self._offer_resolved = 0     # offer cleared → a future offer is fresh again
            return None
        learner, off = self._offer()
        if off == 0:
            return None      # nobody is being given Exp, or this one can't be offered it: says nothing about the lingering offer, so remember it
        if off == self._offer_resolved and (learner == self._offer_learner or not self._learn_prompt_running()):
            return None      # already declined/accepted and lingering — unless the game is really asking it of another Pokémon
        if not self._learn_armed and not self._delete_box_live():
            return None      # not armed and no box on screen → ignore a lingering offer
        self._offer_learner = learner
        note = self._drive_pending_learn()
        self._learn_armed = False
        # Remember whatever offer still lingers now, so we don't re-drive it next turn.
        # (Read AFTER driving: back-to-back same-level learns leave the LAST move's id.)
        self._offer_resolved = self._move_to_learn()
        return note

    def _drive_pending_learn(self) -> str | None:
        """Frame-step the level-up move-learn flow to completion, resolving each delete
        box per policy, for whichever Pokémon it belongs to. Entered only
        with a move genuinely pending. Advances in SMALL steps so a box halts us at the
        ~2-frame interactive window (lms==1) instead of being mashed; handles back-to-
        back same-level learns (Bulbasaur L15). Terminates on the battle's own state —
        a normal input menu or the overworld — never on the lingering learnMoveState."""
        from game.state import GameContext
        from game.constants import Addr
        note = None
        # Iterations since we last resolved a box. We CANNOT terminate on
        # gBattlerControllerFuncs (CHOOSE_ACTION/MOVE): that value goes STALE during the
        # end-of-battle victory/level-up sequence (it reads CHOOSE_ACTION even though no
        # menu is up), which bailed the driver before the box ever appeared. Instead we
        # end on the overworld (wild battle) or, for a battle that continues (trainer),
        # when no further box has appeared for a while — the learn flow is over.
        idle = 0
        resolves = 0
        for _ in range(300):
            if self._delete_box_live():
                resolves += 1
                if resolves > 3:                      # three tries at one prompt and it still stands: stop pressing (a watched run looped on it for 13 min)
                    return f"{note + '; ' if note else ''}the move-learn prompt would not resolve — left alone"
                n = self._resolve_move_learn()
                note = f"{note}; {n}" if note else n
                idle = 0
                continue
            if self.reader.detect_context() == GameContext.OVERWORLD:
                return note   # battle ended (a box lives in CB2_BATTLE, so only the
                              # overworld — not the stale controller func — ends the flow)
            if self._learner()[0] is None:
                return note   # everybody has had their Exp: no box can follow, and an A now would land in the next menu
            idle += 1
            if idle > 24:
                return note   # no further box appeared — the learn flow is done and the
                              # battle has resumed (trainer battle continues past it)
            # Advance the "wants to learn"/result text one step. wait_until_idle can
            # land us exactly on a freshly-interactive box, so re-check lms after it
            # and bail to the top (to resolve) rather than pressing A — otherwise the A
            # bleeds through the ~2-frame lms==1 window as an accept. After pressing,
            # watch frame by frame so the next A never lands on a box either.
            self._wait_idle()
            ptr = self.mgba.read32(Addr.BATTLE_SCRIPT_PTR)
            if self.mgba.read8(Addr.LEARN_MOVE_STATE) == 1:
                if Addr.SCRIPT_LEARN_START <= ptr < Addr.SCRIPT_LEARN_DELETE:
                    # learnMoveState LINGERS at 1 from an earlier prompt, so the "…is trying to learn X" texts run while it already reads 1. They need a button to move on
                    # (the old code's mashing of B through its phantom "box" did that by accident): the policy's own answer, so a press that lands on the box when it
                    # opens is the one we would give anyway — A if we would learn the move, B if we would decline.
                    self.mgba.tap("A" if self._learn_would_accept() else "B")
                    self.mgba.tick(6)
                    idle = 0
                continue
            self.mgba.tap("A")
            for _ in range(6):
                self.mgba.tick(1)
                if self.mgba.read8(Addr.LEARN_MOVE_STATE) == 1:
                    break
        return note
