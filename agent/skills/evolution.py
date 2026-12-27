"""Post-battle evolution scene: let it run with A, never cancel with B.
See agent.lm_studio_client.AgentClient (which inherits EvolutionMixin)."""


class EvolutionMixin:


    def _in_evolution_scene(self) -> bool:
        """True while the post-battle evolution scene is on screen (its own callback).
        A normal battle end goes straight to the overworld, so this is unambiguous."""
        from game.constants import Addr
        return self.mgba.read32(Addr.GMAIN_CALLBACK2) == Addr.CB2_EVOLUTION

    def _finish_evolution(self) -> bool:
        """Let an active evolution scene run to completion by advancing with A. NEVER
        press B here — B cancels the evolution ("Huh? … stopped evolving!"), which is
        why a levelled-up lead never evolved (the scene flickers into IN_MENU and the
        agent dismissed it with B). Returns True if it drove a scene. (#… allow-evolution)"""
        if not self._in_evolution_scene():
            return False
        for _ in range(200):
            if not self._in_evolution_scene():
                break
            if not self._answer_evolution_move():
                self.mgba.tap("A")
            self.mgba.tick(4)
        return True

    def _answer_evolution_move(self) -> bool:
        """The new form is offered a move and knows four: answer by the same rule as after a battle's level-up (agent/skills/movelearn.py). A alone said YES and then took the first move of
        the list, whichever it was. True if a question was waiting."""
        from game.constants import Addr
        raw = self.mgba.read_range(Addr.TASKS_BASE, Addr.TASK_COUNT * Addr.TASK_STRIDE)
        for at in range(0, len(raw), Addr.TASK_STRIDE):
            if raw[at + 4] and int.from_bytes(raw[at:at + 4], "little") == Addr.EVO_TASK:
                break
        else:
            return False

        def data(i: int) -> int:
            return int.from_bytes(raw[at + 8 + 2 * i:at + 10 + 2 * i], "little")
        if data(Addr.EVO_STATE) != Addr.EVO_REPLACE_MOVE or data(Addr.EVO_LEARN_STATE) != Addr.EVO_WAIT_YES_NO:
            return False
        idx = self._offer_plan(data(Addr.EVO_PARTY_ID))
        delete_box = data(Addr.EVO_LEARN_YES) == Addr.EVO_SHOW_MOVES         # else "Stop learning it?"
        self.mgba.tap("A" if delete_box == (idx is not None) else "B")
        if delete_box and idx is not None:
            self._forget_on_summary(idx)
        return True

    def _settle_evolution(self) -> bool:
        """Call right after a battle ends. The evolution scene launches a few frames
        AFTER the battle's return-to-field, so a single _in_evolution_scene() check can
        miss it; wait briefly for it to appear, then complete it (A, never B). Exits
        immediately once we're back on the field (the common no-evolution case). Returns
        True if it completed an evolution. Used by every deterministic battle-end path so
        the model never sees the flickering scene and cancels it with B."""
        from game.state import GameContext
        for _ in range(20):
            if self._finish_evolution():
                self._offer_notes()              # log what became of a move the new form was offered
                return True
            if self.reader.detect_context() == GameContext.OVERWORLD:
                return False
            self.mgba.tick(2)
        return False
