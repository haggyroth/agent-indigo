"""What every skill mixin may assume about the emulator — in ONE place.

Skills used to ask `getattr(self.mgba, "wait_until_idle", None)` in 20 places because the (removed) HTTP backend predated the
native binding's idle detector. The capability check now lives here; an emulator that lacks the method is a test fake, not a
code path the skills must know about.
"""
import logging

logger = logging.getLogger("agent.skills")
_LOGGED: set = set()


def log_once(key: str, msg: str, *args) -> None:
    """Log a failure the code deliberately tolerates, once per kind — a silent `except: pass` hid them completely."""
    if key not in _LOGGED:
        _LOGGED.add(key)
        logger.warning(msg, *args, exc_info=True)


# Tools whose own answer already names the call that carries on (go_to), or that are not worth calling again as they were.
NO_RESUME = frozenset({"go_to", "go_to_map", "walk_to", "press_button"})


def call_text(name: str, args: dict) -> str:
    """A tool call as the model writes it, without the arguments left at their default: shop(item='Max Potion', quantity=3)."""
    shown = [f"{k}={str(v).lower() if isinstance(v, bool) else repr(v)}" for k, v in args.items() if v not in ("", None, False)]
    return f"{name}({', '.join(shown)})"


class SkillBase:
    def _screen_now(self) -> str:
        """What is up instead of the free field, and how to get rid of it ('' = nothing). For a tool that only works on the field: "not in a menu/battle" left the model guessing."""
        from game.state import GameContext
        for _ in range(20):                                # a fade or an animation passes by itself
            ctx = self.reader.detect_context()
            if ctx != GameContext.TRANSITIONING:
                break
            self.mgba.tick(8)
        return {GameContext.IN_BATTLE: "You are in a battle: finish it first.",
                GameContext.DIALOG_OPEN: "A text box is open: call advance_dialog() first.",
                GameContext.IN_MENU: "A menu or a choice is open: answer it (answer_prompt) or call close_menus() first.",
                GameContext.OVERWORLD: ""}.get(ctx, "The screen is still changing: call it again.")

    def _wait_idle(self) -> None:
        """Let the game finish its text / animation before the next input (native backend; a no-op where unsupported)."""
        fn = getattr(self.mgba, "wait_until_idle", None)
        if fn:
            fn()
