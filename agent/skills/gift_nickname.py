"""The 'give it a nickname?' question a gift Pokémon asks, handed to the model.

Every gift (the Eevee, the Magikarp, a Dojo Hitmon, a revived fossil, a Game Corner prize, the Silph Co. Lapras) ends in the same Yes/No box and then the same naming screen
— the box variant when the party was full. The skill that collects it plays up to that box and returns `_gift_nick_handoff`; `answer_prompt` and `enter_name` come back through
here, which also plays the rest of the giver's script (the "sent to the PC" text, a closing speech, the flag some scripts only set at the end) back to the field.
`quest('eevee nonick')` keeps the species name without asking. The starter is not handled here: its scene carries on into the rival's battle (agent/skills/newgame.py)."""
from agent.skills.newgame import nickname_by_model
from game.naming import NamingDriver
from game.state import GameContext

_ENTER = "enter_name('<a nickname, up to 10 letters>')"


class GiftNicknameMixin:
    def _gift_nick_wanted(self, words=None) -> bool:
        return nickname_by_model(self._quest_opts if words is None else words)

    def _owned_count(self) -> int:
        return len(self.reader.read_party()) + len(self.reader.read_boxes())

    def _gift_nick_up(self) -> bool:
        """The nickname question, or the naming screen an A press already opened. Ask only once the Pokémon has been given: any Yes/No box answers to this."""
        return NamingDriver(self.mgba).active() or self._menus.choice_live()

    def _gift_nick_ask(self) -> str:
        sp = self._gift_nick.upper()
        if NamingDriver(self.mgba).active():
            return f"The naming screen is open — name it yourself: {_ENTER}, or answer_prompt('no') to keep {sp}."
        return f"The game now asks 'Do you want to give a nickname to {sp}?' — name it yourself: answer_prompt('yes'), then {_ENTER}; or answer_prompt('no') to keep {sp}."

    def _gift_nick_handoff(self, species: str, got: str, after: str = "") -> str:
        self._gift_nick = species
        return " ".join(p for p in (got, self._gift_nick_ask(), after) if p)

    def _gift_nick_open(self) -> str:
        """The reminder to return instead of starting anything else while a gift waits for its name; '' when none does."""
        if not self._gift_nick:
            return ""
        if not NamingDriver(self.mgba).active() and self.reader.detect_context() == GameContext.OVERWORLD:
            self._gift_nick = None                    # answered some other way (close_menus, a state load)
            return ""
        return f"Your new {self._gift_nick} is still waiting for its name, so nothing else was done. {self._gift_nick_ask()}"

    def _gift_nick_yes(self) -> bool:
        """YES at the box, then wait for the keyboard (it fades in over about a second). True once it is open."""
        nd = NamingDriver(self.mgba)
        if not nd.active():
            self._menus.answer_prompt("yes")
            for _ in range(60):
                if nd.active():
                    break
                self.mgba.tick(10)
        return nd.active()

    def _gift_nick_finish(self) -> str:
        """Play the rest of the giver's script back to the field. B only: it advances text and can't confirm anything."""
        self._gift_nick = None
        nd = NamingDriver(self.mgba)
        for _ in range(120):
            self.mgba.tick(25)
            if nd.active():
                continue                              # still fading out
            if self.reader.detect_context() == GameContext.OVERWORLD:
                self.mgba.tick(40)                    # a gap between two text boxes reads as the field for a moment
                if self.reader.detect_context() == GameContext.OVERWORLD:
                    return "Back on the field."
            else:
                self.mgba.tap("B")
        return "There is still text on screen — advance_dialog()."

    def _gift_nick_answer(self, answer: str) -> str | None:
        """answer_prompt while a gift waits for its name. None = this is not about the gift: answer the box the usual way."""
        if not self._gift_nick:
            return None
        nd = NamingDriver(self.mgba)
        if not nd.active() and not self._menus.choice_live():
            return None
        species = self._gift_nick
        if str(answer).strip().lower() in ("yes", "y", "true", "1", "ok", "confirm"):
            return f"Answered YES. The naming screen is open — {_ENTER}." if self._gift_nick_yes() else "Answered YES, but the naming screen has not opened yet — try enter_name in a moment."
        if nd.active():
            nd.abort()                                # an empty box + OK keeps the species name
        else:
            self._menus.answer_prompt("no")
        return f"Kept the name {species.upper()}. {self._gift_nick_finish()}"

    def _gift_nick_enter(self, name: str) -> str | None:
        """enter_name while a gift waits for its name (at the box, the YES is pressed for it). None = not about a gift."""
        if not self._gift_nick:
            return None
        nd = NamingDriver(self.mgba)
        if not nd.active():
            if not self._menus.choice_live():
                return None
            if not self._gift_nick_yes():
                return "Couldn't open the naming screen — answer_prompt('yes'), then call enter_name again."
        out = nd.enter_name(name)
        if not out.startswith("Named"):
            return out                                # still on the keyboard: the model tries another name
        return f"{out} {self._gift_nick_finish()}"
