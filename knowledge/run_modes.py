"""The kinds of run `RUN_MODE` selects (pure; no I/O). What differs per mode lives here: its name, the tools it hides, and the block it adds to the system prompt.

  hall_of_fame    the story to the Hall of Fame (default)
  completionist   past the Hall of Fame until the completion target (knowledge.completion), or a budget
  nuzlocke        the story to the Hall of Fame under Nuzlocke rules, ENFORCED by the harness (knowledge.nuzlocke, agent.nuzlocke): a rule the model can break is not a Nuzlocke
"""
from dataclasses import dataclass

HALL_OF_FAME, COMPLETIONIST, NUZLOCKE = "hall_of_fame", "completionist", "nuzlocke"
MODES = (HALL_OF_FAME, COMPLETIONIST, NUZLOCKE)
NUZLOCKE_HIDDEN = {
    "save_state": "there are no save states to make or load", "load_state": "there are no save states to make or load",
    "link_trade": "a traded-in Pokémon comes from no area's encounter",
}
# RUN_GOAL is the older setting: `completion` means the completionist mode.
_GOAL_MODE = {"hall_of_fame": HALL_OF_FAME, "completion": COMPLETIONIST}


def resolve_mode(run_mode: str, run_goal: str = "") -> str:
    """The mode from RUN_MODE and the older RUN_GOAL (both lower-cased, "" = unset). ValueError on an unknown value or on a pair that contradicts each other — a typo must not quietly start a
    different kind of run."""
    run_mode, run_goal = (run_mode or "").strip().lower(), (run_goal or "").strip().lower()
    if run_mode and run_mode not in MODES:
        raise ValueError(f"Invalid RUN_MODE {run_mode!r}: use {', '.join(MODES)}")
    if run_goal and run_goal not in _GOAL_MODE:
        raise ValueError(f"Invalid RUN_GOAL {run_goal!r}: use 'hall_of_fame' or 'completion'")
    if not run_mode:
        return _GOAL_MODE.get(run_goal, HALL_OF_FAME)
    if run_goal == "completion" and run_mode != COMPLETIONIST:
        raise ValueError(f"RUN_GOAL=completion contradicts RUN_MODE={run_mode}: remove RUN_GOAL")
    return run_mode


@dataclass(frozen=True)
class NuzlockeOptions:
    """The optional rules (the core ones — first encounter, fainted is dead, nicknames, a blackout ends the run, no state loads — are not optional)."""
    dupes: bool = True            # a species whose evolution line is already caught does not use up the area
    shiny: bool = True            # a shiny may always be caught
    level_cap: bool = False       # no Pokémon above the next Gym Leader's ace (the Champion's, after eight badges) may be taken into that fight
    battle_items: bool = True     # False: only Poké Balls may be used from the Bag in battle


def rules_text(o: NuzlockeOptions) -> str:
    """The system-prompt section of a Nuzlocke run. The harness enforces every rule; this tells the model what to plan around."""
    lines = [
        "## NUZLOCKE RUN — these rules are enforced by the game harness",
        "- **One catch per area.** Only the FIRST wild Pokémon you meet in an area can be caught (counted once you have Poké Balls). Flee it or knock it out and that area is spent. The "
        "observation's NUZLOCKE line says whether the encounter in front of you counts.",
    ]
    if o.dupes:
        lines.append("- Dupes clause: a species whose evolution line you have already caught does not use up the area (and cannot be caught there).")
    if o.shiny:
        lines.append("- Shiny clause: a shiny may always be caught.")
    lines += [
        "- Gifts and one-off static Pokémon (Snorlax, the legendaries) are free: they use up no area.",
        "- **A Pokémon that faints is DEAD.** It cannot fight, be revived or come back; heal() moves it to the graveyard in the PC. Switch out BEFORE a Pokémon faints — keeping them alive "
        "matters more than winning fast. Over-level, heal often, and flee wild fights that could kill.",
        "- Every catch needs a nickname.",
        "- **A blackout ends the run.** There are no retries: save_state and load_state do not exist here (ignore any advice to use them).",
    ]
    if o.level_cap:
        lines.append("- Level cap: no Pokémon above the next Gym Leader's strongest (the Champion's, after eight badges) may go into that fight. Box the ones over it.")
    if not o.battle_items:
        lines.append("- No Bag items in battle except Poké Balls.")
    return "\n".join(lines)


def completionist_text() -> str:
    """The system-prompt section of a completionist run. Information, never a wall: only the Gym order is a default of the harness, and the model can still walk up to a Leader."""
    return "\n".join((
        "## COMPLETIONIST RUN — the Hall of Fame is not the end",
        "- The target is every area (trainers and items), all 151 Kanto species, every side quest and the achievements. `quest('todo')` is the one list of them: what is open where you stand, "
        "what can be lost by moving on, and what is already lost.",
        "- A missing species: `quest('hunt <species>')` finds a wild one (grass, cave, water, rocks, rod); one that evolves by level: `grind(pokemon='<name>')`.\n"
        "- `quest('achievements')` names the quest() that earns each reward where there is a script.",
        "- Finish an area while you are in it with `quest('sweep <area>')`. Do what can be LOST before the point of no return (the observation says so).",
        "- Hidden items count: the sweep and `pick_up_items` take every one on the map. A few are buried underfoot and need the Itemfinder (quest('itemfinder')); Game Corner coins need the Coin Case.",
        "- Fight a Gym's trainers BEFORE its Leader: beating the Leader marks them all beaten and they are gone. challenge_leader() (and quest('<gym>')) does them first for you.",
        "- Species one save cannot get (other starters and fossil, the other Hitmon, more Eevee, FireRed exclusives, Mew) come from the trade partner with `link_trade`; give it a spare.",
    ))


def hidden_tools(mode: str) -> frozenset:
    """Tools the model is not offered (and is refused) in `mode`."""
    return frozenset(NUZLOCKE_HIDDEN) if mode == NUZLOCKE else frozenset()
