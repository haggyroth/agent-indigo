from agent.skills.base import log_once
from datetime import datetime
from config import (endpoint_host, is_local_url, redact_endpoint, LLM_API_KEY, PER_SAVE_JOURNALS, START_NEW_GAME, RESUME, CHECKPOINT_EVERY, MODEL_NAME, TEMPERATURE, START_FROM_SAVE, START_FROM_STATE, SAVE_IN_PLACE, MAX_STEPS,
                    USE_VISION, BATTLE_STYLE, PROGRESS_PATH, MAX_LLM_CALLS, TOKEN_BUDGET,
                    LLM_BASE_URL, MAX_WALL_SECONDS, LOG_LEVEL, STATUS_EVERY, RUN_GOAL, RUN_MODE, NUZLOCKE_OPTIONS)
from knowledge.run_modes import COMPLETIONIST, HALL_OF_FAME, NUZLOCKE, NuzlockeOptions, completionist_text, rules_text
from agent.nuzlocke import NuzlockeRun
from memory.nuzlocke_ledger import NuzlockeLedger, new_run_id
from game.memory_reader import LeafGreenReader
from game.options import apply_battle_style
from game.state import GameContext, GameState, StateDiff, can_battle, wiped_out
from game.tilemap_reader import TilemapReader
from agent.lm_studio_client import AgentClient
from agent.llm_retry import LLMFatalError
from agent import events
from memory.short_term import ShortTermMemory
from memory.long_term import LongTermMemory
from memory.battle_journal import BattleJournal, BattleRecord
from knowledge.system_prompt import build_system_prompt
from knowledge.navigation import MAP_NAMES
from knowledge.places import place_name
from knowledge.shopping import item_label
from knowledge.leafgreen_data import BADGE_BIT_MILESTONE, GYMS
from game.constants import Addr
from agent.observation import build_observation
from rich.console import Console
from dataclasses import dataclass, field
from typing import Callable, Optional
from pathlib import Path
import os, time, sys, traceback

console = Console()


class StartPointError(RuntimeError):
    """The save / state the run was asked to start from could not be loaded. Raised instead of carrying on from the power-on
    screen: a run (or an eval scenario) that silently plays a new game is worse than no run (#370)."""

# Where uncaught per-tick exceptions are recorded (full tracebacks). The console
# only shows a scrolling summary; this file is the durable record for debugging a
# run after the fact. Sits alongside progress.json in the logs dir.
ERRORS_LOG = Path(PROGRESS_PATH).parent / "errors.log"

# Bail out if this many decision ticks fail in a row. A persistent fault (LLM
# endpoint down, poisoned message history, a coding bug) would otherwise spin
# forever at ~1 Hz printing the same line; stopping cleanly saves progress and
# surfaces the failure instead of hiding it.
MAX_CONSECUTIVE_ERRORS = 30

# A whiteout sequence needs a handful of A presses (6 per pass). If the whole party still reads fainted after this many passes the recovery is
# not progressing (a hung sequence, or a misread party): end the episode as stalled instead of tapping forever.
MAX_BLACKOUT_PASSES = 40


def _log_exception(exc: Exception) -> None:
    """Append a timestamped full traceback to ERRORS_LOG (best-effort)."""
    try:
        ERRORS_LOG.parent.mkdir(parents=True, exist_ok=True)
        with open(ERRORS_LOG, "a") as f:
            # An SDK error quotes the request URL and the provider's reply: keep the endpoint's key and URL out of a file that gets pasted into bug reports.
            f.write(redact_endpoint(f"\n===== {datetime.now().isoformat(timespec='seconds')} "
                                    f"{type(exc).__name__}: {exc} =====\n" + traceback.format_exc(), LLM_BASE_URL, LLM_API_KEY))
    except Exception:
        pass  # logging must never mask the original error


def _party_brief(s: GameState) -> list:
    """Compact party snapshot for the run log: [species, level, hp, max_hp]."""
    out = []
    for p in s.party:
        out.append([getattr(p, "species_name", getattr(p, "species", "?")),
                    getattr(p, "level", 0), getattr(p, "current_hp", 0),
                    getattr(p, "max_hp", 0)])
    return out


def _run_summary(client, steps: int) -> str:
    """One-line end-of-run tally: steps, what happened (the event-stream statistics) and LLM usage (spend visibility)."""
    return (f"steps={steps}  {events.stats_line()}  "
            f"llm_calls={client.llm_calls}  tokens={client.total_tokens} "
            f"(prompt={client.total_prompt_tokens}, completion={client.total_completion_tokens}, cached={client.total_cached_tokens})  "
            f"cost={_cost_text(client)}")


def _cost_text(client) -> str:
    """'$1.2345' (what the run cost at the provider's published rates), '$0.0000 (local)' for a free local endpoint, or 'n/a (why)'."""
    from agent.pricing import money
    usd = getattr(client, "cost_usd", None)
    if usd is None:
        return f"n/a ({getattr(client, 'cost_note', '') or 'no price known'})"
    rates = client._price()
    return money(usd) + (" (local)" if rates is not None and rates.source == "local" else "")


# A goal predicate: given the live state + long-term memory, has the episode's
# objective been met? Used by the eval harness (run_episode(goal=...)); None for
# an open-ended real run.
Goal = Callable[[GameState, LongTermMemory], bool]


@dataclass
class AgentRuntime:
    """Everything a decision loop needs, built once. Shared by the real run
    (main) and the eval harness so the two never drive the game differently."""
    mgba:    object
    reader:  LeafGreenReader
    client:  AgentClient
    ltm:     LongTermMemory
    stm:     ShortTermMemory
    journal: BattleJournal
    tilemap: TilemapReader


@dataclass
class EpisodeResult:
    """Outcome of one run_episode() call — the eval scorecard for a scenario."""
    reason:            str            # goal | nuzlocke_over | max_steps | max_wall | max_llm_calls | token_budget | stalled | interrupted | error_budget | llm_error
    passed:            bool           # goal predicate satisfied
    steps:             int
    llm_calls:         int
    prompt_tokens:     int
    completion_tokens: int
    final_map:         tuple[int, int]
    final_pos:         tuple[int, int]
    badges:            int
    stats:             dict = field(default_factory=dict)    # events.run_stats(): battles by outcome, catches, level-ups, faints…
    milestones:        list[str] = field(default_factory=list)
    stuck_ratio:       float = 0.0    # of the overworld ticks that follow a movement tool, the fraction where the player (map + tile) has not moved
    goal_desc:         str = ""
    cost_usd:          float | None = None    # dollars at the provider's published per-token rates (None = no price for the model; the API itself reports no cost)
    cached_tokens:     int = 0        # prompt tokens served from the server's prompt cache (0 when the endpoint doesn't report it)
    post_game_steps:   int = 0        # decision ticks played after the Hall of Fame (a completion run)
    dex_owned:         int = 0        # Kanto species caught at the end
    achievements:      int = 0        # RetroAchievements of the LeafGreen set unlocked here at the end (local tracking, #358)
    achievement_points: int = 0       # their points (of 781)
    run_mode:          str = HALL_OF_FAME    # knowledge.run_modes
    nuzlocke:          dict = field(default_factory=dict)    # a Nuzlocke's deaths, area encounters and why it ended

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens

    def summary(self) -> str:
        flag = "PASS" if self.passed else "----"
        return (f"[{flag}] {self.reason}  steps={self.steps}  "
                f"map={self.final_map} pos={self.final_pos}  badges={self.badges}  "
                f"stuck={self.stuck_ratio:.0%}  llm_calls={self.llm_calls}  "
                f"tokens={self.total_tokens}" + (f" cost=${self.cost_usd:.4f}" if self.cost_usd else "") + (f" (cached {self.cached_tokens / self.prompt_tokens:.0%} of prompt)" if self.cached_tokens and self.prompt_tokens else ""))

    def to_dict(self) -> dict:
        d = dict(self.__dict__)
        d["total_tokens"] = self.total_tokens
        return d


# Tools / presses that are meant to move the player: a decision tick is only "stuck" when one of these ran and the player is still where the tick before began.
_NAV_ACTIONS = frozenset({"go_to", "walk_to", "go_to_map", "fly_to", "quest", "pick_up_items", "use_hm", "fish",
                          "press:Up", "press:Down", "press:Left", "press:Right"})


def _is_nav(actions) -> bool:
    return any(a in _NAV_ACTIONS for a in actions or ())


def _guard_stop(run: "_RunState", client, wall_deadline: float, max_steps: int) -> Optional[tuple[str, str]]:
    """The run caps, in the order they are checked: (reason, message) of the first one hit, else None. Called at the TOP of every loop iteration
    (so no `continue` path — the blackout recovery, the transition auto-tap — can skip it) and again after each completed decision."""
    if max_steps and run.step_count >= max_steps:
        return "max_steps", f"Reached max_steps={max_steps} — stopping."
    if MAX_LLM_CALLS and client.llm_calls >= MAX_LLM_CALLS:
        return "max_llm_calls", f"Reached MAX_LLM_CALLS={MAX_LLM_CALLS} — stopping."
    if TOKEN_BUDGET and client.total_tokens >= TOKEN_BUDGET:
        return "token_budget", f"Reached TOKEN_BUDGET={TOKEN_BUDGET} — stopping."
    if TOKEN_BUDGET and client.llm_calls and not client.total_tokens and not run.no_usage_warned:
        run.no_usage_warned = True
        console.print("[yellow]⚠ This LLM endpoint reports no token usage, so TOKEN_BUDGET cannot stop the run. Set MAX_LLM_CALLS or MAX_WALL_SECONDS to cap it.[/]")
    if wall_deadline and time.time() >= wall_deadline:
        return "max_wall", "Reached the wall-clock cap — stopping."
    return None


def _status_line(state, ltm, client, reader, step: int, t_start: float) -> str:
    """The periodic one-line status: where the run stands without reading the whole scrollback."""
    try:
        party = ", ".join(f"{p.nickname or p.species_name} L{p.level} {p.current_hp}/{p.max_hp}" for p in state.party)
        bag = reader.read_bag()
        balls = sum(bag.get(b, 0) for b in (1, 2, 3, 4))
        money = reader.read_money()
        dex = reader.read_pokedex()[0]
    except Exception:
        log_once("main._status_line", "main._status_line: tolerated failure (continuing with a default)")
        party, balls, money, dex = "?", "?", "?", "?"
    mins = (time.time() - t_start) / 60
    return (f"STATUS step {step} · badges {ltm.data['badges_earned']}/8 · [{party}] · ¥{money} · balls {balls} · dex {dex}/151 · "
            f"LLM {client.llm_calls} calls / {client.total_tokens // 1000}k tok · {mins:.0f} min wall")


def _frame_chroma(mgba) -> float:
    """Mean chroma (max−min channel) over a coarse grid of the framebuffer.

    The FRLG quest-log recap renders the whole screen in a heavily *desaturated*
    palette (chroma ≈ 8–15), while normal gameplay is full color (chroma ≈ 60+).
    That gap is what lets us tell the recap apart from real play. Native backend
    only; returns a high value if no framebuffer is available so callers treat it
    as "not a recap".
    """
    fb_fn = getattr(mgba, "framebuffer", None)
    if fb_fn is None:
        return 999.0
    fb = fb_fn()
    W, H = 240, 160
    total = count = 0
    for y in range(0, H, 9):
        for x in range(0, W, 9):
            i = (y * W + x) * 4
            total += max(fb[i], fb[i + 1], fb[i + 2]) - min(fb[i], fb[i + 1], fb[i + 2])
            count += 1
    return total / count


# Above this mean chroma the screen is full-color gameplay; below it we're still
# in the desaturated quest-log recap. The two regimes are ~8 vs ~60, so the exact
# cutoff is not sensitive.
_RECAP_CHROMA_CUTOFF = 40.0


def _has_control(mgba, reader) -> bool:
    """True only if the player actually responds to input — the definitive test
    for *real* overworld control vs. the quest-log recap (which ignores the D-pad
    and only ends on B). The chroma gate alone false-positives on a bright recap
    frame or mid-fade (#79), so we confirm by moving.

    Note the Gen III turn-vs-step rule: the FIRST press of a direction you are not
    already facing only TURNS the character (no tile change); the second press
    steps. So we press each direction TWICE before concluding it didn't move —
    otherwise a real, controllable player reads as stuck. Any axis that steps ⇒
    control; we restore position with two opposite presses (turn, then step).
    """
    if reader.detect_context() != GameContext.OVERWORLD:
        return False
    for mv, back in (("Down", "Up"), ("Right", "Left"), ("Up", "Down"), ("Left", "Right")):
        before = reader.read_player_pos()
        mgba.tap(mv)                          # may only turn to face mv
        if reader.read_player_pos() == before:
            mgba.tap(mv)                      # now step
        if reader.read_player_pos() != before:
            mgba.tap(back)                    # turn back
            mgba.tap(back)                    # step back → restore origin
            return True
    return False


def drive_into_gameplay(mgba, reader, attempts: int = 4) -> bool:
    """Boot from the loaded battery save through the pre-gameplay gates into real
    player control. Returns True once normal gameplay is CONFIRMED (the player
    responds to input), retrying the whole boot up to `attempts` times because the
    recap skip is timing-flaky (#79).

    Two gates, each with its own tell:

      1. **Title screen / Continue menu** — not in the game world yet (map bank
         reads 0). Press A until a map loads (this taps through "PRESS START" and
         selects Continue).
      2. **Quest recap** ("Previously on your quest…") — the trap. It auto-plays a
         desaturated replay of recent events and *masquerades as OVERWORLD*
         (field callback, no fade, no menu), so detect_context() and position
         both lie: the recap even auto-animates the player. Neither A-mashing nor
         waiting escapes it — **B skips it**, and the palette snaps back to full
         color when it clears. We press B until the frame is no longer desaturated
         (see _frame_chroma) AND the player actually responds to input
         (_has_control) — chroma alone isn't enough.
    """
    for _attempt in range(attempts):
        mgba.reset()
        reader.reset_caches()                 # a power cycle: nothing read before it is still true
        mgba.run_frames(200)                  # boot logos

        for _ in range(80):                   # gate 1: title + Continue → game world
            if mgba.read8(Addr.MAP_BANK) != 0:
                break
            mgba.tap("A")

        for _ in range(120):                  # gate 2: skip the recap with B
            if _frame_chroma(mgba) > _RECAP_CHROMA_CUTOFF:
                mgba.tick(10)                 # let the last transition settle
                if _has_control(mgba, reader):
                    return True               # full color AND input-responsive
            mgba.tap("B")
        # This attempt never reached confirmed control — reset and try again.
    return False                              # budget exhausted; hand off anyway


def build_runtime(*, start_save: str = START_FROM_SAVE,
                  start_state: str = START_FROM_STATE,
                  new_game: bool = START_NEW_GAME,
                  rom_path: str = "",
                  save_in_place: bool = False,
                  ltm_path: Optional[str] = None,
                  journal_path: Optional[str] = None,
                  fresh_session: bool = True,
                  verbose: bool = True,
                  run_mode: str = HALL_OF_FAME,
                  nuzlocke_options: NuzlockeOptions = NuzlockeOptions()) -> Optional[AgentRuntime]:
    """Connect to the emulator, load the requested start point, and build every
    component the decision loop needs. Returns None if the emulator isn't ready; raises StartPointError if a requested
    start_state / start_save is missing or cannot be loaded (the run never falls back to a new game on its own).

    The battery save is file-backed (an in-game save rewrites the file), so `start_save` is booted from a throw-away COPY unless `save_in_place` is True —
    only a real play-through (main() with SAVE_IN_PLACE) asks for that. Evals, tests and scripted runs can never modify the save they start from (#464).

    run_mode (knowledge.run_modes) is passed in, not read from the environment, so evals and tests are unaffected by the maintainer's .env; main() passes RUN_MODE. A Nuzlocke run starts from a new
    game or resumes a Nuzlocke run (StartPointError otherwise).

    ltm_path / journal_path isolate persistent state — the eval harness points
    them at a scratch dir so a scenario never touches the real logs/progress.json.
    """
    def say(msg):
        if verbose:
            console.print(msg)

    if verbose:
        console.rule("[bold cyan]Agent Indigo")
    from game.mgba_core import NativeMGBAClient
    mgba = NativeMGBAClient(rom_path or None)
    if not mgba.verify_connection():
        say("[red]ERROR: emulator not ready or wrong ROM.[/]")
        say("Expected AGB-BPGE (Pokemon LeafGreen). Check ROM_PATH and that the binding is built (python -m game._mgba_build).")
        return None
    say(f"[green]Loaded ROM: {mgba.get_game_title()} ({mgba.get_game_code()})")

    # Warn on the one config that can run up real money: a non-local LLM endpoint
    # with no stopping condition at all. The run still proceeds (the user may want
    # it), but the cost exposure should be explicit rather than silent.
    _is_local = is_local_url(LLM_BASE_URL)
    if not _is_local and not (MAX_STEPS or MAX_LLM_CALLS or TOKEN_BUDGET):
        say(f"[yellow]⚠ Cloud endpoint ({endpoint_host(LLM_BASE_URL)}) with no run cap "
            f"(MAX_STEPS / MAX_LLM_CALLS / TOKEN_BUDGET all unset) — this "
            f"loop is unbounded and will keep spending until interrupted.[/]")

    reader = LeafGreenReader(mgba, decrypt=True)

    # Optionally load an mGBA save STATE directly — instant, no title/Continue/
    # recap. Takes precedence over start_save (native only).
    if new_game:
        mgba.reset()
        mgba.run_frames(600)                  # the boot logos: the game then sits on the title screen, waiting for quest('new_game')
        say("[green]New game: booted to the title screen (no save loaded)[/]")
    elif start_state:
        if not Path(start_state).is_file():
            raise StartPointError(f"start state not found: {start_state}")
        if not mgba.load_state_file(start_state):
            raise StartPointError(f"could not load save state: {start_state} (corrupt, or saved by a different libmgba?)")
        mgba.tick(30)   # let post-load fade/flags settle before first read
        s = reader.read_state()
        say(f"[green]Loaded save state: {start_state} "
            f"({place_name((s.map_bank, s.map_id))}, pos ({s.player_x},{s.player_y}))[/]")
    # Otherwise, optionally boot from a battery save and drive to "Continue" so the
    # agent starts in real gameplay instead of the new-game intro (native only).
    elif start_save:
        if not Path(start_save).is_file():
            raise StartPointError(f"save not found: {start_save}")
        from game.boot_save import boot_copy
        if not mgba.load_save(start_save if save_in_place else boot_copy(start_save)):
            raise StartPointError(f"could not load save: {start_save}")
        got_control = drive_into_gameplay(mgba, reader)
        where = f"map {mgba.read8(Addr.MAP_BANK)}/{mgba.read8(Addr.MAP_ID)}"
        if got_control:
            say(f"[green]Continued from save: {start_save} ({where})[/]")
        else:
            say(f"[yellow]Continued from save but could not confirm player "
                f"control ({where}) — may still be in the quest recap[/]")

    tilemap = TilemapReader(mgba)
    # A Nuzlocke's ledger lives beside the real logs, not beside a per-save journal; an explicit ltm_path (evals, tests) keeps it in that scratch directory.
    ledger_root = (Path(ltm_path).parent if ltm_path else Path(PROGRESS_PATH).parent) / "nuzlocke"
    # The journal belongs to the save/state we just loaded (memory.journals): an old fixture must not inherit the milestones of the newest run. Explicit paths (the eval
    # harness, tests) and a new game keep what they were given / the global journal.
    journal_origin, journal_src = "", (start_state or start_save) if not new_game else ""
    if PER_SAVE_JOURNALS and journal_src and ltm_path is None and journal_path is None:
        from memory import journals
        ltm_path, journal_path, journal_origin = journals.select(journal_src)
        say(f"[cyan]Journal for {Path(journal_src).name}: {journal_origin} ({ltm_path.parent.name})[/]")
    ltm     = LongTermMemory(path=ltm_path)
    if new_game:
        backup = ltm.start_fresh()                  # stale milestones would make quest('new_game') say "already done" at the title
        say("[yellow]New game: the journal starts blank" + (f" (the old one is saved as {backup.name})" if backup else "") + "[/]")
    client  = AgentClient(mgba, reader, ltm)
    client.run_mode = run_mode
    client.nuzlocke = _start_mode(run_mode, ltm, reader, new_game, ledger_root, nuzlocke_options)
    if client.nuzlocke:
        say(f"[bold red]Nuzlocke run {client.nuzlocke.ledger.data['id']}[/] — {len(client.nuzlocke.ledger.deaths)} death(s) so far")
    from config import CONTEXT_TOKENS, MAX_TOKENS, prompt_token_budget
    if CONTEXT_TOKENS:
        say(f"[cyan]Context: {CONTEXT_TOKENS} tokens loaded − {MAX_TOKENS} reply cap → history is fitted to ~{prompt_token_budget()} prompt tokens[/]")
    else:
        say("[dim]CONTEXT_TOKENS is not set: the history is bounded by message count; a context-overflow error teaches the client a ceiling.[/]")
    stm     = ShortTermMemory()
    journal = BattleJournal(path=journal_path)

    if journal_origin == "new":
        from memory import journals
        added = journals.derive_from_cartridge(ltm, reader)
        if added:
            say(f"[yellow]New journal derived from the cartridge: {', '.join(added)}[/]")
    if fresh_session:
        ltm.new_session()
    say(f"Session #{ltm.data['session_count']} | Badges: {ltm.data['badges_earned']}/8 | "
        f"Milestones: {len(ltm.data['milestones'])}")

    # ── Startup badge reconciliation ─────────────────────────────────────────
    # Sync LTM to EXACTLY match the loaded cartridge's badges (the ground truth for
    # this run) — adopting any the save has AND dropping any the journal claims but
    # the save doesn't. A journal left ahead of the save (e.g. testing an older save,
    # or an in-memory gym win that never hit the cartridge) otherwise deadlocks the
    # agent: it thinks a gym is beaten, heads on, and the game's guard NPC marches it
    # back. Read via the RELOCATION-SAFE reader.read_badges() (NOT the fixed
    # Addr.BADGES). Mid-session stays monotonic so a load_state retry can't un-earn.
    _sync = ltm.reconcile_badges_authoritative(reader.read_badges()[1])
    if _sync["dropped"]:
        say(f"[red bold]⚠ Journal was AHEAD of the save — dropped "
            f"{', '.join(_sync['dropped'])} to match the cartridge "
            f"(badges now {ltm.data['badges_earned']}/8). "
            f"Use `python -m tools.reset_journal` for a full reset.[/]")
    from agent.story import make_done_check
    _contradicted = ltm.reconcile_model_milestones(make_done_check(reader, ltm))
    if _contradicted:
        say(f"[yellow]Dropped milestones that this save does not confirm: {', '.join(_contradicted)}[/]")
    if _sync["adopted"]:
        say(f"[yellow]Adopted from the save into LTM: {', '.join(_sync['adopted'])}[/]")

    return AgentRuntime(mgba=mgba, reader=reader, client=client, ltm=ltm,
                        stm=stm, journal=journal, tilemap=tilemap)


@dataclass
class _RunState:
    """Mutable per-tick state carried across the run_episode decision loop.

    Collapses the ~18 free locals the former monolith threaded through each tick
    into one object, so the loop's phases are named helper calls mutating named
    fields instead of a wall of `nonlocal` reads/writes. One instance per episode.
    """
    prev_state: Optional[GameState] = None
    battle_was_active: bool = False
    current_enemy: str = ""
    battle_is_trainer: bool = False
    prev_key_items: Optional[list] = None
    prev_dex_owned: Optional[int] = None
    rematch_sig: Optional[tuple] = None    # the VS Seeker rematch line as last shown (agent.observation._rematch_line)
    sweep_sig: Optional[tuple] = None      # the area-progress line as last shown (agent.observation._sweep_line)
    achv_sig: Optional[tuple] = None       # (achievements, points) as last shown (agent.observation._achievement_line)
    todo_sig: str = ""                     # the completionist objective line as last shown (agent.observation._objective_line)
    achv_seen: Optional[frozenset] = None  # the achievements held when that line last looked: a new one is named when it appears
    bag_sig: Optional[tuple] = None
    sidequest_sig: Optional[tuple] = None  # (open side quests, locked count) as last shown: the digest line only reappears when it changes
    area_shown: Optional[tuple] = None    # the map whose area guide was last shown (see agent.observation._area)
    prev_map_key: Optional[tuple[int, int]] = None
    transitioning_steps: int = 0
    no_usage_warned: bool = False          # TOKEN_BUDGET is set but the endpoint reports no usage: said once
    blackout_active: bool = False
    post_game_steps: int = 0              # decision ticks since the Hall of Fame was in the journal
    postgame_sig: Optional[tuple] = None  # the post-game briefing as last shown (see agent.observation._post_game_line)
    prev_was_nav: bool = False            # the previous decision tick ran a movement tool (what 'stuck' is measured against)
    blackout_passes: int = 0              # consecutive recovery passes with the party still wiped (capped: MAX_BLACKOUT_PASSES)
    decision_ticks: int = 0
    stuck_ticks: int = 0
    step_count: int = 0
    consecutive_errors: int = 0
    one_shot_saved: Optional[tuple] = None   # (species, map) of the Snorlax / legend whose battle-start state is already in slot 9


# gBattleOutcome label (agent.events.battle_outcome_label) -> the LTM counter it bumps. A fled, caught or drawn
# battle is NOT a win (the old rule said "win unless the whole party fainted", so every Run and every Poké Ball
# padded battles_won).
_OUTCOME_COUNTER = {"won": "battles_won", "lost": "battles_lost", "caught": "battles_caught", "fled": "battles_fled",
                    "foe fled": "battles_fled", "broken off": "battles_fled", "foe teleported": "battles_fled", "out of Safari Balls": "battles_fled"}
_JOURNAL_OUTCOME = {"won": "win", "lost": "loss", "drew": "draw"}
_last_ltm_save = 0.0


def _record_battle(s: dict, run: "_RunState", reader: LeafGreenReader,
                   ltm: LongTermMemory, journal: BattleJournal) -> None:
    """Book one finished battle — called by the event stream exactly once per battle wherever it was fought (a
    skill, a tool call or the main loop): counters by real outcome and a journal row with the foe,
    turns and moves actually used."""
    global _last_ltm_save
    ltm.data["total_battles"] = ltm.data.get("total_battles", 0) + 1
    key = _OUTCOME_COUNTER.get(s["outcome"])
    if key:
        ltm.data[key] = ltm.data.get(key, 0) + 1
    if s["outcome"] == "caught":
        ltm.data["pokemon_caught"] = ltm.data.get("pokemon_caught", 0) + 1
        try:
            owned = reader.read_pokedex()[0]
        except Exception:
            log_once("main._record_battle", "main._record_battle: tolerated failure (continuing with a default)")
            owned = None
        if owned is not None:
            run.prev_dex_owned = owned
    if s["outcome"] == "lost" and s.get("map"):
        from knowledge.beat_readiness import beat_for_map
        if (beat := beat_for_map(s["map"])):
            n = ltm.add_beat_loss(beat)
            events.emit("note", f"lost in {beat} (#{n}) — a second loss raises its level bar", log=False)
    foe = (s.get("foe_name") or "").upper().strip()
    bits = [f"{'trainer' if s['trainer'] else 'wild'} {s.get('foe_name') or '?'}", s["outcome"]]
    if s.get("wiped"):
        bits.append("whole party fainted")
    journal.log(BattleRecord(
        timestamp=datetime.now().isoformat(timespec="seconds"),
        location=s.get("where") or "unknown",
        enemy_name=foe or "unknown",
        enemy_level=int(s.get("foe_level") or 0),
        player_lead=s.get("active") or s.get("lead") or "",
        outcome=_JOURNAL_OUTCOME.get(s["outcome"], s["outcome"]),
        turns=int(s.get("turns") or 0),
        moves_used=list(s.get("moves") or []),
        hp_remaining_pct=round(float(s.get("hp_pct") or 0.0), 2),
        notes=", ".join(bits),
    ))
    now = time.time()
    if now - _last_ltm_save > 5 or s["outcome"] in ("lost", "caught"):     # many battles per second inside a skill
        _last_ltm_save = now
        ltm.save()


def _handle_battle_end(run: _RunState) -> None:
    """The tick where `in_battle` flips False: the battle itself was booked by _record_battle (event stream);
    here only the loop's per-battle scratch is reset."""
    run.current_enemy = ""


ACHIEVEMENT_EVERY = 1          # decision ticks between reads of the RetroAchievements checklist (a few hundred flag reads, about 0.6 ms: nothing next to a model call), so an unlock prints on the tick it happens


def _apply_progress(run: _RunState, state: GameState, diff: StateDiff,
                    reader: LeafGreenReader, ltm: LongTermMemory) -> None:
    """Auto-milestones and long-term progress derived from this tick's state diff (badges, key items, the starter).

    Reads `run.prev_state` for "increased" comparisons and updates
    `run.prev_key_items` so the next tick can detect a new key item."""
    if diff.badges_changed:
        # Only record when badge count genuinely increased. A spurious read
        # (e.g. badge_bits glitches 0→non-0→0) triggers badges_changed without
        # state.badges > run.prev_state.badges.
        if run.prev_state is not None and state.badges > run.prev_state.badges:
            # A badge increase means a gym leader was just defeated.
            # Use raw bitmask diff — state.badges is a popcount (0-8), not a
            # bitmask, so "state.badges & ~prev_state.badges" was WRONG.
            newly_set = state.badge_bits & (~run.prev_state.badge_bits & 0xFF)
            for bit in range(8):
                if newly_set & (1 << bit):
                    ms = BADGE_BIT_MILESTONE.get(bit)
                    if ms:
                        ltm.add_milestone(ms)
                        events.emit("milestone", f"milestone: {ms}")
                    gym = next((g for g in GYMS if g["badge_bit"] == bit), None)
                    if gym:
                        ltm.add_badge(gym["leader"])

    # A key item was obtained (one the Key Items pocket did not hold at the last tick).
    key_items = list(reader.read_key_items())
    new = [i for i in key_items if i not in run.prev_key_items] if run.prev_key_items is not None else []
    if new:
        events.emit("key_item", f"key item obtained: {', '.join(item_label(i) for i in new)} (bag now holds {len(key_items)})")
    run.prev_key_items = key_items
    try:
        run.prev_dex_owned = reader.read_pokedex()[0]       # absorbs dex gains from evolutions; catches book theirs in _record_battle
        if run.prev_dex_owned != ltm.data.get("dex_owned"):
            ltm.data["dex_owned"] = int(run.prev_dex_owned)
    except Exception:
        log_once("main._apply_progress", "main._apply_progress: tolerated failure (continuing with a default)")
        pass

    if run.step_count % ACHIEVEMENT_EVERY == 0:
        try:                                                  # the RA checklist, read from the game's flags (a few hundred cheap reads): the eval goals and the scorecard read the journal
            from agent import ra
            from knowledge import ra_progress
            ach_states = ra.states(reader, ltm)
            totals = ra_progress.totals(ach_states)
            ltm.data["achievements"], ltm.data["achievement_points"] = int(totals["yes"][0]), int(totals["yes"][1])
            events.announce_achievements(ach_states)                    # the 🏆 line in the event stream and run.jsonl (the first read of a run is only the baseline)
        except Exception:
            log_once("main._apply_progress.achievements", "main._apply_progress: achievements unreadable (keeping the last count)")

    if reader.read_flag(0x840) and ltm.add_milestone("national_dex", "Prof. Oak enabled the National Pokédex"):         # FLAG_SYS_NATIONAL_DEX
        events.emit("milestone", "milestone: national_dex — the Pokédex goes beyond Kanto")
    if reader.read_flag(0x82C) and ltm.add_milestone("hall_of_fame", "beat the Pokémon League"):          # FLAG_SYS_GAME_CLEAR: set in the Hall of Fame
        events.emit("milestone", "milestone: hall_of_fame — the Pokémon League is beaten, the game is cleared")

    if run.prev_state is not None and state.party_count > run.prev_state.party_count:
        # first-party addition → starter chosen
        if run.prev_state.party_count == 0 and state.party_count == 1:
            starter = state.party[0].species_name or "Unknown"
            if ltm.data.get("starter") is None:
                ltm.data["starter"] = starter
            if ltm.add_milestone("starter_chosen", f"chose {starter}"):
                events.emit("milestone", f"milestone: starter_chosen ({starter})")


def _handle_blackout(run: _RunState, state: GameState, mgba, reader: LeafGreenReader,
                     ltm: LongTermMemory) -> bool:
    """Handle an all-fainted party: announce the blackout once, then advance the game's own whiteout sequence with A (no save reload — that
    would throw away the Exp the loss earned).

    Returns True if the caller should `continue` (the blackout path never falls through to the LLM decision step)."""
    party_wiped = wiped_out(state.party)
    if party_wiped and hasattr(reader, "read_party_fresh"):
        # state.party may be the reader's last-good fallback (an implausible decode returns the PREVIOUS party, which can be the wiped one):
        # confirm with a read that has no fallback before tapping through a whiteout that is not happening.
        fresh = reader.read_party_fresh()
        party_wiped = wiped_out(fresh)
    if not party_wiped:
        run.blackout_active = False   # recovered (respawn/heal) → re-arm
        run.blackout_passes = 0
        return False
    run.blackout_passes += 1
    # Announce ONCE per blackout, not every tick while the party stays fainted.
    if not run.blackout_active:
        run.blackout_active = True
        events.blackout("BLACKOUT — all party fainted")
        try:                                  # a loss INSIDE a gym is remembered: challenge_leader won't be re-tried until the team grows
            from knowledge.map_graph import MAP_KIND
            here = reader.read_current_map()
            if MAP_KIND.get(here) == "gym":
                ltm.data.setdefault("gym_losses", {})[f"{here[0]}/{here[1]}"] = sum(p.level for p in state.party)
        except Exception:
            log_once("main.gym_loss", "main: recording the gym loss failed (challenge_leader will not hold off)")
        ltm.save()
    # A loss is NOT undone: the game's own whiteout (out of Pokémon → rushed to a Center → auto-heal) keeps every level and Exp the party
    # earned in the fight. Reloading a save used to rewind all of that (a watched run re-fought the Elite Four at the levels it had just lost
    # at, throwing away the Exp from the losing attempts). A loss costs only half the money; the model decides whether to train before trying again. The blackout plays a multi-box sequence that only advances on A: press it several times per pass
    # so recovery progresses instead of crawling one box per tick.
    events.emit("note", "advancing the whiteout — the party keeps its Exp, the Center heals it")
    for _ in range(6):
        mgba.tap("A")
        mgba.tick(12)
        if any(can_battle(p) for p in reader.read_party()):
            break   # auto-heal landed — party revived
    return True


def _handle_league_ending(client, mgba) -> bool:
    """Play out the Hall of Fame, the credits and the recap before this tick reads anything: they show maps, flags and contexts that are not the game's
    (see game/league_ending.py). Also what carries on a run resumed from a checkpoint taken in the middle of them. True = the caller should re-read the game."""
    finish = getattr(client, "_finish_league_ending", None)
    note = finish() if finish else ""
    if not note:
        return False
    from game.league_ending import ending_live
    return not ending_live(mgba, client.reader)         # it did not finish: fall through to a normal tick, so the model and the run's caps still get a say


def _save_final_state(ckpt, reason: str, step: int, res: "EpisodeResult", llm_calls: int):
    """Every way a run ends — the goal, a cap (MAX_STEPS / MAX_LLM_CALLS / TOKEN_BUDGET / wall clock), a stall, an error budget, an LLM refusal, Ctrl-C / SIGTERM — leaves
    an emulator state behind: `final_<reason>_<step>.ss1` beside the checkpoints (with the journal snapshot), which `latest.json` points at, so `RESUME=latest` continues exactly
    where the run stopped. Best effort: a failed save never changes how the run ends. The path, or None."""
    if ckpt is None:
        return None
    try:
        return ckpt.save(f"final_{reason}_{step:05d}", step, {"map": list(res.final_map), "badges": res.badges, "reason": reason, "llm_calls": llm_calls}, permanent=True)
    except Exception:
        return None


def run_episode(rt: AgentRuntime, *, goal: Optional[Goal] = None, goal_desc: str = "",
                max_steps: int = 0, max_wall_s: float = MAX_WALL_SECONDS,
                verbose: bool = True, run_log=None,
                should_stop: Optional[Callable[[], str]] = None) -> EpisodeResult:
    """Drive the decision loop until the goal is met, a cap is hit, or the run is
    interrupted / exceeds the error budget. Returns an EpisodeResult scorecard.

    With goal=None and max_steps=0 this is the open-ended real run (what main()
    uses). The eval harness passes a goal predicate + step budget per scenario.
    Spend caps (MAX_LLM_CALLS/TOKEN_BUDGET) always apply as a safety net.

    The body is a thin phase sequence — battle bookkeeping, milestone / progress updates,
    observation, blackout recovery, and the LLM decision — each a helper above.
    Only the per-tick locals (state/diff/in_battle) and loop accounting live here.
    """
    global _last_ltm_save
    _last_ltm_save = 0.0                         # the save throttle belongs to ONE episode: a previous scenario's timestamp must not delay this one's first save
    mgba, reader, client = rt.mgba, rt.reader, rt.client
    ltm, stm, journal, tilemap = rt.ltm, rt.stm, rt.journal, rt.tilemap

    run = _RunState()
    t_start = time.time()
    wall_deadline = time.time() + max_wall_s if max_wall_s else 0.0
    from memory.run_log import NullRunLog
    rlog = run_log or NullRunLog()
    client.run_log = rlog
    events.configure(console if verbose else None, rlog, LOG_LEVEL)
    events.on_battle_end(lambda s: _record_battle(s, run, reader, ltm, journal))
    nz = getattr(client, "nuzlocke", None)
    if nz:
        def _nuzlocke_battle_end(s):
            client.nuzlocke_tick()
            if s.get("outcome") == "lost" or s.get("wiped"):       # a loss inside a skill: the party is already healed again, so the HP can't say it
                for line in nz.end(f"blackout — lost to {s.get('foe_name') or 'the foe'}"):
                    events.emit("nuzlocke", line)
        events.on_battle_end(_nuzlocke_battle_end)
    ckpt = None
    if getattr(rlog, "dir", None) and hasattr(mgba, "save_state_file"):      # (also with CHECKPOINT_EVERY=0: the run's final state below is always saved)
        from memory.checkpoints import CheckpointManager
        from memory import journals as _journals
        ckpt = CheckpointManager(rlog.dir / "checkpoints", mgba.save_state_file, CHECKPOINT_EVERY,
                                 on_save=lambda p: (ltm.save(), _journals.snapshot(p, ltm.path, journal.path)), on_drop=_journals.drop_snapshot)
    _s0 = reader.read_state()
    rlog.event("start", map=[_s0.map_bank, _s0.map_id], pos=[_s0.player_x, _s0.player_y],
               badges=_s0.badges, party=_party_brief(_s0), goal=goal_desc)

    def _result(reason: str, passed: bool, s: Optional[GameState] = None) -> EpisodeResult:
        res = _result_inner(reason, passed, s)
        final = _save_final_state(ckpt, reason, run.step_count, res, client.llm_calls)
        if final and verbose:
            console.print(f"[cyan]Final state saved: {final} — RESUME=latest continues from here.[/]")
        rlog.event("end", **res.to_dict(), **({"final_state": str(final)} if final else {}))
        rlog.write_meta(result=res.to_dict(), **({"final_state": str(final)} if final else {}))
        return res

    def _result_inner(reason: str, passed: bool, s: Optional[GameState] = None) -> EpisodeResult:
        if s is None:
            try:
                s = reader.read_state()
            except Exception:              # a read failing inside an exit path must not mask the real exit reason
                s = run.prev_state
        return EpisodeResult(
            reason=reason, passed=passed, steps=run.step_count,
            stats=events.run_stats(), llm_calls=client.llm_calls,
            prompt_tokens=client.total_prompt_tokens,
            completion_tokens=client.total_completion_tokens,
            cached_tokens=client.total_cached_tokens,
            cost_usd=(round(client.cost_usd, 6) if getattr(client, "cost_usd", None) is not None else None),
            final_map=(s.map_bank, s.map_id) if s else (0, 0), final_pos=(s.player_x, s.player_y) if s else (0, 0),
            badges=ltm.data["badges_earned"],
            milestones=list(ltm.data.get("milestones", [])),
            stuck_ratio=round(run.stuck_ticks / run.decision_ticks, 3) if run.decision_ticks else 0.0,
            goal_desc=goal_desc,
            run_mode=getattr(client, "run_mode", HALL_OF_FAME),
            nuzlocke=({"over": nz.over, "deaths": nz.ledger.deaths, "areas": nz.ledger.data["areas"]} if nz else {}),
            post_game_steps=run.post_game_steps, dex_owned=int(ltm.data.get("dex_owned", 0) or 0),
            achievements=int(ltm.data.get("achievements", 0) or 0), achievement_points=int(ltm.data.get("achievement_points", 0) or 0),
        )

    while True:
        try:
            # A level-up can trigger an evolution scene on return to the field. It
            # flickers between TRANSITIONING and IN_MENU, so the model kept cancelling
            # it with B and the lead never evolved. Complete it here (advance with A,
            # never B) before anything else acts, so the model never sees it.
            if client._in_evolution_scene():
                client._finish_evolution()
            if _handle_league_ending(client, mgba):
                continue
            state = reader.read_state()
            diff  = reader.diff(run.prev_state, state)

            # Goal reached? (eval harness only; no-op for the open-ended real run.)
            if goal is not None and goal(state, ltm):
                if verbose:
                    console.print(f"[green bold]GOAL reached: {goal_desc}[/]")
                ltm.save()
                return _result("goal", True, state)

            # An outside observer (the scripted chain's stall detector) says the run is going nowhere: end it, with the reason
            # in the scorecard — a run 15 chain had recorded its stall at call ~100 and then spent 5,400 more calls repeating it.
            if should_stop is not None:
                why = should_stop()
                if why:
                    if verbose:
                        console.print(f"[yellow]Stopping — stalled: {why}[/]")
                    ltm.save()
                    return _result("stalled", False, state)

            poll = getattr(client, "poll_state", None)
            if poll:
                poll()
            if nz:
                if nz.over:                                   # before the whiteout handling below: there is no comeback to play out
                    if verbose:
                        console.print(f"[red bold]NUZLOCKE OVER — {nz.over}. {_run_summary(client, run.step_count)}[/]")
                    ltm.save()
                    return _result("nuzlocke_over", False, state)

            hit = _guard_stop(run, client, wall_deadline, max_steps)
            if hit:                                   # before ANY `continue` path below can skip the caps
                if verbose:
                    console.print(f"[green]{hit[1]} {_run_summary(client, run.step_count)}[/]")
                ltm.save()
                return _result(hit[0], False, state)

            in_battle = state.context == GameContext.IN_BATTLE
            if in_battle and not run.battle_was_active:
                stm.reset_for_new_battle()
                # Classify the battle from gBattleTypeFlags (set at battle init).
                run.battle_is_trainer = bool(mgba.read32(Addr.BATTLE_TYPE_FLAGS)
                                             & Addr.BATTLE_TYPE_TRAINER)
                # Identify the opponent from memory (gEnemyParty[0]) — do NOT rely
                # on the model to read the species off the screen (it guessed wrong).
                enemy = reader.read_enemy_lead()
                run.current_enemy = (enemy.species_name or "").upper().strip() if enemy else ""
                client._current_opponent = run.current_enemy

            # Keep the opponent identity fresh from memory every battle tick (it
            # can load a frame or two after the battle callback, and the lead
            # changes when a trainer sends out its next Pokémon). Memory is
            # authoritative — never let the model's guess override it.
            if in_battle:
                enemy = reader.read_enemy_lead()
                if enemy and enemy.species_name:
                    run.current_enemy = enemy.species_name.upper().strip()

            # ── Battle end detection ────────────────────────────────────────
            if run.battle_was_active and not in_battle:
                _handle_battle_end(run)
            # Save the pre-update value so the auto-tap guard below can see
            # whether we were in battle on the PREVIOUS tick (battle_was_active
            # is about to be overwritten with the current tick's value).
            was_in_battle_prev_tick = run.battle_was_active
            run.battle_was_active = in_battle

            # Auto-advance a stuck dialog / transition with A. Fires for
            # DIALOG_OPEN (where NPC/sign/item dialogs live) and TRANSITIONING
            # (post-warp/fade message boxes). Not IN_MENU — pressing A there would
            # select a menu item.
            # Guards:
            #   • not in_battle            — don't tap during a battle turn
            #   • not was_in_battle_prev_tick — don't tap on the first tick after
            #                                  leaving IN_BATTLE; context can read
            #                                  TRANSITIONING during post-battle
            #                                  animations and turn-change fades
            if (state.context in (GameContext.DIALOG_OPEN, GameContext.TRANSITIONING)
                    and not in_battle
                    and not was_in_battle_prev_tick):
                run.transitioning_steps += 1
                # Auto-advance a genuine transition/dialog by tapping A. This branch
                # `continue`s BEFORE the step/wall-clock budget checks below, so it must
                # be BOUNDED — a game state stuck in TRANSITIONING would otherwise tap A
                # forever and bypass every guardrail (an eval hung here for hours). The
                # wall-clock cap is enforced inline, and after a cap we fall through so a
                # normal step runs (LLM re-engages + the budgets get checked).
                if wall_deadline and time.time() >= wall_deadline:
                    ltm.save()
                    return _result("max_wall", False, state)
                if 5 <= run.transitioning_steps < 45:
                    mgba.tap("A")
                    console.print("[dim]transition: tap A[/]")
                    mgba.tick()
                    continue
            else:
                run.transitioning_steps = 0

            apply_battle_style(mgba, BATTLE_STYLE)     # SHIFT: the free switch after a trainer's Pokémon faints (a loaded state can revert it)

            # Refresh tilemap cache whenever the map changes
            map_key = (state.map_bank, state.map_id)
            if map_key != run.prev_map_key:
                tilemap.refresh()
                stm.reset_for_new_map()
                # Town-visit tracking
                town_name = MAP_NAMES.get(map_key)
                if town_name and state.map_bank == 3 and state.map_id < 19:
                    if ltm.add_town(town_name):
                        events.emit("town", f"new town: {town_name}")
                run.prev_map_key = map_key

            # ── Auto-milestones / long-term progress from the state diff ────────
            events.observe(reader)                    # books any battle that just ended (see _record_battle)
            _apply_progress(run, state, diff, reader, ltm)

            # ── Adaptive Exp. Share: the lowest-level Pokémon holds it (a no-op without one) ──
            if state.context == GameContext.OVERWORLD and not in_battle:
                try:
                    if (moved := client._maintain_exp_share()):
                        events.emit("note", moved)
                        state.party = reader.read_party()                         # the held item changed: the observation reads the fresh party
                except Exception:
                    log_once("main.exp_share", "main: the Exp. Share upkeep failed (continuing without it)")

            # ── Build observation string ─────────────────────────────────────
            obs = build_observation(state=state, diff=diff, in_battle=in_battle,
                                    run=run, reader=reader, tilemap=tilemap,
                                    ltm=ltm, stm=stm, map_key=map_key,
                                    trip=getattr(client, "_trip", None), grind=getattr(client, "_grind_run", None), nuzlocke=nz,
                                    ball_thrown_at=getattr(client, "_ball_thrown_at", 0),
                                    run_mode=getattr(client, "run_mode", HALL_OF_FAME))
            events.emit("note", f"OBS: {obs[:140]}", debug=True, log=False)

            # ── Blackout check ───────────────────────────────────────────────
            if _handle_blackout(run, state, mgba, reader, ltm):
                if run.blackout_passes >= MAX_BLACKOUT_PASSES:
                    events.emit("note", f"the whiteout has not recovered after {run.blackout_passes} passes — stopping as stalled")
                    snap = getattr(rlog, "dir", None)
                    if snap and hasattr(mgba, "save_state_file"):
                        try:
                            (snap / "stalls").mkdir(parents=True, exist_ok=True)
                            mgba.save_state_file(str(snap / "stalls" / "blackout.ss1"))
                        except Exception:
                            log_once("main.blackout_snapshot", "main: could not save the blackout stall snapshot (ignored)")
                    ltm.save()
                    return _result("stalled", False, state)
                continue

            # ── LLM decision step ────────────────────────────────────────────
            from agent.story import make_done_check
            ltm.adopt_proven_milestones(make_done_check(reader, ltm))       # before the prompt: its story phase reads them
            client.set_system(build_system_prompt(ltm, journal, state,
                                                   current_enemy=run.current_enemy,
                                                   nuzlocke=rules_text(nz.options) if nz else "",
                                                   completionist=completionist_text() if getattr(client, "run_mode", "") == COMPLETIONIST else ""))
            screenshot = client.capture_screenshot() if USE_VISION else None
            reasoning, actions = client.step(obs, screenshot)
            if actions:
                stm.record_action(";".join(actions), state.player_x, state.player_y)
            elif reasoning:
                stm.record_action(reasoning[:80], state.player_x, state.player_y)
            if reasoning:
                events.emit("note", f"💭 {reasoning[:160]}", major=False, log=False)

            # set_opponent is now only a fallback — memory (read_enemy_lead) is
            # authoritative and refreshed each tick above. Use the tool's value
            # only if we somehow couldn't read the opponent from memory.
            if not run.current_enemy and client._current_opponent:
                run.current_enemy = client._current_opponent
            # Clear on battle end
            if not in_battle:
                client._current_opponent = ""

            # A full decision tick completed without raising — reset the
            # consecutive-error budget. (The transition/blackout `continue` paths
            # above don't reach here, but they don't raise either, so the counter
            # simply holds; only a real exception grows it.)
            run.consecutive_errors = 0

            # Stuck tracking: the previous decision tick ran a movement tool and the player (map AND tile) is still where that tick began. Dialogue, menus, shopping and
            # healing are not movement, and a warp that lands on the same coordinates is still a change of map. Surfaced as EpisodeResult.stuck_ratio for the eval harness.
            if state.context == GameContext.OVERWORLD and run.prev_state is not None and run.prev_was_nav:
                run.decision_ticks += 1
                if (state.map_bank, state.map_id, state.player_x, state.player_y) == \
                        (run.prev_state.map_bank, run.prev_state.map_id, run.prev_state.player_x, run.prev_state.player_y):
                    run.stuck_ticks += 1
            run.prev_was_nav = _is_nav(actions)

            run.prev_state = state
            mgba.tick()
            if "hall_of_fame" in ltm.data.get("milestones", []):
                run.post_game_steps += 1

            run.step_count += 1
            rlog.event("tick", step=run.step_count, ctx=state.context.name,
                       map=[state.map_bank, state.map_id],
                       pos=[state.player_x, state.player_y], badges=state.badges,
                       party=_party_brief(state), obs=obs, reasoning=(reasoning or "")[:1500],
                       actions=actions,
                       llm_calls=client.llm_calls, tokens=client.total_tokens)
            if STATUS_EVERY and run.step_count and run.step_count % STATUS_EVERY == 0:
                events.emit("status", _status_line(state, ltm, client, reader, run.step_count, t_start), major=False)
            if ckpt and CHECKPOINT_EVERY > 0:
                saved = ckpt.maybe(run.step_count, state.badges, state.context.name,
                                   meta={"map": [state.map_bank, state.map_id], "badges": state.badges,
                                         "party": _party_brief(state), "llm_calls": client.llm_calls})
                if saved:
                    events.emit("checkpoint", f"checkpoint saved: {getattr(saved, 'name', saved)}", major=False)
            hit = _guard_stop(run, client, wall_deadline, max_steps)
            if hit:                                   # (spend caps stop cleanly, like max_steps: an unattended run can't run up a bill, or hang for hours on a degrading model)
                if verbose:
                    console.print(f"[green]{hit[1]} {_run_summary(client, run.step_count)}[/]")
                ltm.save()
                return _result(hit[0], False, state)

        except KeyboardInterrupt:
            if verbose:
                console.print(f"\n[red]Stopped.[/] {_run_summary(client, run.step_count)}")
            ltm.save()
            return _result("interrupted", False)
        except LLMFatalError as e:
            # Bad credentials, exhausted quota, unknown model: no retry can fix it, so end the run with the reason instead of
            # spending the error budget (and, for a quota 429, hours of backoff) on it.
            _log_exception(e)
            if verbose:
                console.print(f"[red bold]LLM endpoint refused the run: {e.reason}[/] {_run_summary(client, run.step_count)}")
            ltm.save()
            return _result("llm_error", False)
        except Exception as e:
            run.consecutive_errors += 1
            _log_exception(e)
            if verbose:
                console.print(f"[red]Error ({run.consecutive_errors}/{MAX_CONSECUTIVE_ERRORS}): "
                              f"{type(e).__name__}: {redact_endpoint(str(e), LLM_BASE_URL, LLM_API_KEY)}[/] — see {ERRORS_LOG}")
                console.print_exception(max_frames=4)
            if run.consecutive_errors >= MAX_CONSECUTIVE_ERRORS:
                if verbose:
                    console.print(f"[red bold]{run.consecutive_errors} consecutive errors — "
                                  f"stopping. Full tracebacks in {ERRORS_LOG}. "
                                  f"{_run_summary(client, run.step_count)}[/]")
                ltm.save()
                return _result("error_budget", False)
            time.sleep(1.0)


# Process exit status by EpisodeResult.reason. 0 = the goal, or a cap the operator asked for (MAX_STEPS / MAX_LLM_CALLS / TOKEN_BUDGET / MAX_WALL_SECONDS: a bounded smoke run
# that reaches its bound is a success). 1 = the run broke (stalled, error budget, the LLM endpoint refused). 2 = it could not start (see StartPointError). 130 = Ctrl-C.
EXIT_CODES = {"goal": 0, "max_steps": 0, "nuzlocke_over": 0, "max_llm_calls": 0, "token_budget": 0, "max_wall": 0,
              "stalled": 1, "error_budget": 1, "llm_error": 1, "interrupted": 130}


def exit_code(reason: str) -> int:
    return EXIT_CODES.get(reason, 1)             # an unknown reason is a failure, never a silent 0


def _resume_state() -> str:
    """Resolve RESUME ('latest' or a path) to a checkpoint file, or '' when RESUME is unset (a normal start).
    A RESUME that cannot be resolved raises StartPointError: carrying on "normally" would start a different run (START_FROM_SAVE, possibly the real save, or a fresh boot) after a
    single scrolled line — the rule of #370 applies to RESUME too (#465)."""
    if not RESUME:
        return ""
    if RESUME.lower() != "latest":
        path = os.path.expanduser(RESUME)
        if not os.path.exists(path):
            raise StartPointError(f"RESUME={RESUME}: no such checkpoint")
        return path
    from memory.checkpoints import find_latest
    info = find_latest(PROGRESS_PATH.parent / "runs")
    if not info:
        raise StartPointError("RESUME=latest: no checkpoint found under logs/runs")
    console.print(f"[cyan]Resuming from checkpoint {info['tag']} (step {info['step']}, saved "
                  f"{info['time']}): {info.get('meta', {})}[/]")
    return info["path"]


def _cleared_this_run(ltm):
    """Goal predicate: the Hall of Fame milestone was recorded DURING this run. A run that starts after the game is already cleared (a post-credits save,
    or logs/progress.json kept from an earlier run) must not end at step 0."""
    had = "hall_of_fame" in ltm.data.get("milestones", [])
    return lambda _s, l: not had and "hall_of_fame" in l.data.get("milestones", [])


def _start_mode(run_mode: str, ltm, reader, new_game: bool, ledger_root: Path, options: NuzlockeOptions) -> Optional[NuzlockeRun]:
    """Tie the journal to the run's mode and, for a Nuzlocke, open its ledger. A Nuzlocke cannot be entered or left mid-game: its first encounters and deaths would be unknown (entering), or
    forgotten (leaving). hall_of_fame and completionist differ only in where they stop, so a journal moves freely between them."""
    saved = "" if new_game else ltm.data.get("run_mode", "")
    if saved == NUZLOCKE and run_mode != NUZLOCKE:
        raise StartPointError(f"this journal belongs to a Nuzlocke run: set RUN_MODE=nuzlocke to resume it (RUN_MODE is {run_mode})")
    if run_mode == NUZLOCKE and not new_game and saved != NUZLOCKE:
        raise StartPointError("a Nuzlocke run starts from a new game (START_NEW_GAME=true) or resumes a Nuzlocke run (RESUME=latest)")
    if run_mode != NUZLOCKE:
        ltm.data["run_mode"] = run_mode
        ltm.save()
        return None
    run_id = new_run_id() if new_game else ltm.data.get("nuzlocke_id", "")
    if not new_game and not (run_id and (ledger_root / f"{run_id}.json").is_file()):
        raise StartPointError(f"the ledger of this Nuzlocke run is missing ({ledger_root}): without it the dead would return, so the run cannot be resumed")
    ledger = NuzlockeLedger(run_id, ledger_root)
    if ledger.over:
        raise StartPointError(f"this Nuzlocke run is over ({ledger.over}): start a new game")
    ledger.save()
    ltm.data.update(run_mode=run_mode, nuzlocke_id=run_id)
    ltm.save()
    return NuzlockeRun(reader, ledger, options)


def _completion_goal(rt):
    """Goal predicate for RUN_GOAL=completion: the completion target of knowledge.completion.reached (the Hall of Fame, the Pokédex, side quests, areas and achievements). Evaluated from the
    live game each tick once the game is cleared; any unreadable value counts as 'not yet', so a read hiccup never ends a run early."""
    from agent import objectives
    from agent.story import side_ctx, story_status
    from knowledge import completion

    def goal(_state, ltm) -> bool:
        try:
            ctx = side_ctx(rt.reader)
            if not ctx.game_clear:                       # the rest is hundreds of reads: not before the Hall of Fame
                return False
            snap = objectives.snapshot(rt.reader, ltm, hidden=True)
            return completion.reached(snap, story_status(rt.reader, ltm), ctx)
        except Exception:
            return False
    return goal


def main():
    try:
        resume = _resume_state()
        rt = build_runtime(verbose=True, save_in_place=SAVE_IN_PLACE, run_mode=RUN_MODE, nuzlocke_options=NUZLOCKE_OPTIONS,
                           **({"start_state": resume, "new_game": False} if resume else {}))     # RESUME outranks a START_NEW_GAME left in .env
    except StartPointError as e:
        console.print(f"[red bold]Cannot start: {e}[/]")
        sys.exit(2)
    if rt is None:
        sys.exit(1)
    from memory.run_log import RunLog
    rlog = RunLog(PROGRESS_PATH.parent / "runs")
    rlog.write_meta(model=MODEL_NAME, backend="native", run_mode=RUN_MODE, run_goal=RUN_GOAL, max_steps=MAX_STEPS,
                    max_llm_calls=MAX_LLM_CALLS, token_budget=TOKEN_BUDGET,
                    start_from_save=START_FROM_SAVE, use_vision=USE_VISION,
                    temperature=TEMPERATURE, started=time.strftime("%Y-%m-%d %H:%M:%S"))
    console.print(f"[cyan]Run log: {rlog.dir}[/]")
    import signal

    def _terminated(signum, frame):                                  # a kill / the app's Stop button: end like Ctrl-C does (progress saved, a final state written) instead of dying mid-frame
        raise KeyboardInterrupt
    try:
        signal.signal(signal.SIGTERM, _terminated)
    except (ValueError, OSError):                                    # not the main thread / no such signal: Ctrl-C still works
        pass
    try:
        if RUN_GOAL == "completion":
            goal, desc = _completion_goal(rt), "Completion: the Hall of Fame, the Kanto Pokédex (151) and every side quest"
        else:
            goal, desc = _cleared_this_run(rt.ltm), "Hall of Fame (the game is cleared)"
        result = run_episode(rt, max_steps=MAX_STEPS, verbose=True, run_log=rlog, goal=goal, goal_desc=desc)
    finally:
        rlog.close()
    # run_episode already printed the stop line. The exit status says WHY it stopped (see EXIT_CODES) so a wrapping shell/CI can tell a bounded run that
    # reached its cap from one that broke.
    code = exit_code(result.reason)
    if code:
        sys.exit(code)


if __name__ == "__main__":
    main()
