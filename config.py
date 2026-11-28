from pathlib import Path
from dotenv import load_dotenv
import atexit
import os
import shutil
import sys
import tempfile

load_dotenv()

PROJECT_ROOT = Path(__file__).parent

# ── Env parsing helpers ────────────────────────────────────────────────────────
# Numeric env vars are read through _env_int/_env_float so a typo (MAX_STEPS=200a)
# or an out-of-range value fails loudly at startup naming the variable, instead of
# a bare ValueError stack trace from some later module.

def _env_int(name: str, default: int, *, minimum: int | None = None,
             maximum: int | None = None) -> int:
    """Read an integer env var, exiting with a clear message on a bad value."""
    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise SystemExit(f"Invalid integer for {name}: {raw!r}") from exc
    if minimum is not None and value < minimum:
        raise SystemExit(f"{name}={value} is below minimum {minimum}")
    if maximum is not None and value > maximum:
        raise SystemExit(f"{name}={value} is above maximum {maximum}")
    return value


def _env_float(name: str, default: float, *, minimum: float | None = None,
               maximum: float | None = None) -> float:
    """Read a float env var, exiting with a clear message on a bad value."""
    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        value = float(raw)
    except ValueError as exc:
        raise SystemExit(f"Invalid float for {name}: {raw!r}") from exc
    if minimum is not None and value < minimum:
        raise SystemExit(f"{name}={value} is below minimum {minimum}")
    if maximum is not None and value > maximum:
        raise SystemExit(f"{name}={value} is above maximum {maximum}")
    return value


# ── Emulator ──────────────────────────────────────────────────────────────────
# The agent drives libmgba in-process (the only backend). Requires the compiled
# binding (python -m game._mgba_build) and `brew install mgba`.
ROM_PATH          = os.path.expanduser(
                        os.getenv("ROM_PATH", "~/mgba-http/Pokemon_LeafGreen.gba"))

# ── Run control ───────────────────────────────────────────────────────────────
# START_FROM_SAVE: path to a battery .sav to load and "Continue" into at startup
#   (native backend) instead of booting a new game. Empty = boot the ROM as-is.
# MAX_STEPS: stop after N decision steps (0 = run until interrupted). Useful for
#   bounded smoke/eval runs.
START_FROM_SAVE   = os.path.expanduser(os.getenv("START_FROM_SAVE", ""))
# SAVE_IN_PLACE: whether a real run (python main.py) writes in-game saves THROUGH to START_FROM_SAVE (default true: the save_game tool is meant to persist). The cartridge save is
#   file-backed, so with false the run boots from a throw-away copy and the file is never touched. Evals, tests and scripted runs always boot from a copy (#464).
SAVE_IN_PLACE     = os.getenv("SAVE_IN_PLACE", "true").strip().lower() not in ("0", "false", "no", "off")
# START_FROM_STATE: path to an mGBA save STATE (.ss*) to load directly at startup
#   (native backend). Loads instantly into exactly that scene — no title screen,
#   no Continue, no quest-log recap. Takes precedence over START_FROM_SAVE.
#   Handy for testing from a fixed spot (e.g. the Pallet Town exterior).
START_FROM_STATE  = os.path.expanduser(os.getenv("START_FROM_STATE", ""))
# START_NEW_GAME: boot the ROM to the TITLE SCREEN with no save loaded (native backend) — the model then starts the game itself with quest('new_game')
#   (title → names → Oak's lab → starter → the rival → Oak's parcel). Takes precedence over START_FROM_SAVE / START_FROM_STATE.
START_NEW_GAME    = os.getenv("START_NEW_GAME", "").strip().lower() in ("1", "true", "yes", "on")
# New-game choices a HUMAN can fix for the model (used by quest('new_game')). Leave them blank and the MODEL chooses its starter, its name and its rival's name (and nicknames its starter
#   and its Lapras) itself; set any one and the model is told the choice is already made (the rest fall back to bulbasaur / RED / BLUE, no nicknames). Options in the call override these.
#   STARTER      bulbasaur | charmander | squirtle      (default bulbasaur)
#   PLAYER_NAME  up to 7 letters                          (default RED)
#   RIVAL_NAME   up to 7 letters                          (default BLUE)
STARTER           = os.getenv("STARTER", "").strip().lower()
PLAYER_NAME       = os.getenv("PLAYER_NAME", "").strip()
RIVAL_NAME        = os.getenv("RIVAL_NAME", "").strip()
# RESUME: "latest" (newest checkpoint under logs/runs/*/checkpoints/) or a path to a checkpoint .ss1 —
#   loads it as START_FROM_STATE, so a cancelled/stuck run continues from its last checkpoint.
RESUME            = os.getenv("RESUME", "").strip()
# CHECKPOINT_EVERY: save an emulator checkpoint every N decision ticks (and on every new badge); 0 = off.
CHECKPOINT_EVERY  = _env_int("CHECKPOINT_EVERY", 20, minimum=0)
MAX_STEPS         = _env_int("MAX_STEPS", 0, minimum=0)
# BATTLE_STYLE: the in-game Option 'BATTLE STYLE'. "shift" (default) = after a trainer's Pokémon faints the game asks 'Will you change POKéMON?' before
#   the next one comes out — a FREE switch (no turn lost), which is how a lagging teammate gets into the fight. "set" = no such prompt. "" = leave
#   whatever the save has. Written into SaveBlock2 every step (game/options.py), so a loaded state or a fresh save cannot undo it.
BATTLE_STYLE      = os.getenv("BATTLE_STYLE", "shift").strip().lower()
# LEAGUE_LOSS_RULE / LEAGUE_LOSS_BUMP: an OPTIONAL rule that raises the Elite Four's recommended levels after every loss in the League (the base levels are always a wall, see
#   knowledge/beat_readiness.py). LEAGUE_LOSS_BUMP levels (default 2) are added to the best-Pokémon and team-depth levels per loss. LEAGUE_LOSS_RULE: "advise" (default) = after a loss,
#   quest('elite_four') tells the model once per loss that the bar went up and training is encouraged, then lets the next call go ahead (the model keeps its autonomy);
#   "wall" = the raised levels are refused on every call too; "off" = no escalation at all (base levels only).
LEAGUE_LOSS_RULE  = os.getenv("LEAGUE_LOSS_RULE", "advise").strip().lower()
LEAGUE_LOSS_BUMP  = _env_int("LEAGUE_LOSS_BUMP", 2, minimum=0)
# LOG_LEVEL: how much of the game-event stream (agent/events.py) the terminal shows — "quiet" (milestones: catches,
#   badges, level-ups, battle results, faints), "events" (default: + every tool call and the quieter events),
#   "debug" (+ observations/reasoning). STATUS_EVERY: a one-line status (party, money, balls, tokens) every N ticks.
LOG_LEVEL         = os.getenv("LOG_LEVEL", "events").strip().lower()
STATUS_EVERY      = _env_int("STATUS_EVERY", 25, minimum=0)
# RUN_GOAL: when a run is DONE. "hall_of_fame" (default) = the Hall of Fame is recorded (bounded runs, the evals); "completion" = keep playing past it until the completion target
#   (the Kanto Pokédex and every side quest, knowledge/completion.py) is reached — or a budget (MAX_STEPS, TOKEN_BUDGET, MAX_WALL_SECONDS …) ends the run.
RUN_GOAL          = os.getenv("RUN_GOAL", "hall_of_fame").strip().lower()
if RUN_GOAL not in ("hall_of_fame", "completion"):
    raise SystemExit(f"Invalid RUN_GOAL {RUN_GOAL!r}: use 'hall_of_fame' or 'completion'")
# IV_PEEK_BEFORE_CATCH: show a WILD Pokémon's IV quality in the battle observation before the catch. Off by default — a human
#   player has no IV readout in Gen III, so the model judges a specimen after catching it (inspect_pokemon / the catch
#   report). Turn on for selective-catching experiments; runs with it on are not comparable to runs with it off.
IV_PEEK_BEFORE_CATCH = os.getenv("IV_PEEK_BEFORE_CATCH", "false").strip().lower() == "true"
# USE_VISION: attach the live screenshot (and overhead area maps) to the model.
# Set false for text-only models, or models whose vision is unstable/blows the
# context window — the observation string carries the key state either way.
USE_VISION        = os.getenv("USE_VISION", "true").lower() == "true"

# ── Live viewer (native backend only) ─────────────────────────────────────────
# Show a window rendering the game as the agent plays. Requires pygame.
SHOW_WINDOW       = os.getenv("SHOW_WINDOW",  "false").lower() == "true"
USE_RUNNING_SHOES = os.getenv("USE_RUNNING_SHOES", "true").lower() != "false"   # hold B while walking once the Running Shoes are owned (twice the speed); false = always walk
VIEWER_SCALE      = _env_int("VIEWER_SCALE", 3, minimum=1)    # 240x160 -> 720x480
VIEWER_FPS        = _env_int("VIEWER_FPS", 120, minimum=0)    # playback pace cap; 0 = uncapped

# ── LLM endpoint ──────────────────────────────────────────────────────────────
# The agent uses an OpenAI-compatible client, so it works with LM Studio locally
# OR any OpenAI-compatible cloud endpoint (OpenAI, OpenRouter, Together, Groq,
# Anthropic's OpenAI-compat endpoint, …). To use a cloud model, set:
#   LLM_BASE_URL   e.g. https://api.openai.com/v1  or  https://openrouter.ai/api/v1
#   LLM_API_KEY    your provider key (kept out of git via .env)
#   MODEL_NAME     the provider's model id
# Defaults point at a local LM Studio server with a placeholder key.
# The old LM_STUDIO_BASE variable is still honoured as a fallback for LLM_BASE_URL.
LLM_BASE_URL      = os.getenv("LLM_BASE_URL",
                              os.getenv("LM_STUDIO_BASE", "http://localhost:1234/v1"))
# LLM_API_KEY: prefer an explicit key. Fall back to OPENAI_API_KEY ONLY when the
# endpoint really is OpenAI — never hand one provider's key to another (a stray
# OPENAI_API_KEY in the shell would otherwise be sent to OpenRouter/Together/Groq).
if "api.openai.com" in LLM_BASE_URL:
    _api_key_default = os.getenv("OPENAI_API_KEY", "lm-studio")
else:
    if os.getenv("OPENAI_API_KEY") and not os.getenv("LLM_API_KEY"):
        print("WARNING: OPENAI_API_KEY is set but LLM_BASE_URL is not an OpenAI "
              "endpoint; refusing to send that key to a third party. Set "
              "LLM_API_KEY explicitly to authenticate.", file=sys.stderr)
    _api_key_default = "lm-studio"
LLM_API_KEY       = os.getenv("LLM_API_KEY", _api_key_default)

# ── Model ─────────────────────────────────────────────────────────────────────
# Change MODEL_NAME to match the model loaded in LM Studio exactly.
#
# MAX_TOKENS is a CAP on the response, not a target — the model stops when it's
# done, so a bigger value just avoids truncating (important for reasoning models,
# where the tool call comes AFTER the reasoning). BUT: prompt + MAX_TOKENS must
# fit the model's *loaded* context window, or every call fails with "Context size
# exceeded". A model with a small loaded context (some quantized builds default
# to 4K–8K) needs a small MAX_TOKENS even though its max context is large — check
# LM Studio's loaded context length, not the model's max.
#
#   Model family                 TEMPERATURE  MAX_TOKENS (if context allows)
#   ────────────────────────────  ──────────   ──────────
#   Reasoning (thinking on)       0.6          4096–8192   ENABLE_THINKING=true
#   Instruct / chat (thinking off) 0.2–0.4     2048
#
# ENABLE_THINKING: set True only for models where LM Studio exposes
# reasoning_content (or <think>…</think>). Has no effect on other models.
MODEL_NAME        = os.getenv("MODEL_NAME",        "qwen/qwen2.5-14b-instruct")
TEMPERATURE       = _env_float("TEMPERATURE", 0.6, minimum=0.0)
MAX_TOKENS        = _env_int("MAX_TOKENS", 4096, minimum=1)
ENABLE_THINKING   = os.getenv("ENABLE_THINKING",   "false").lower() == "true"
# CONTEXT_TOKENS: the model's LOADED context window (LM Studio shows it; not the model's maximum). 0 = unknown. When set, the history is trimmed by estimated TOKENS so
#   prompt + MAX_TOKENS fits (a 5 % margin is kept); when 0 the client learns a ceiling from the first context-overflow error instead (agent/lm_studio_client.py).
CONTEXT_TOKENS    = _env_int("CONTEXT_TOKENS", 0, minimum=0)
if CONTEXT_TOKENS and CONTEXT_TOKENS <= MAX_TOKENS:
    raise SystemExit(f"CONTEXT_TOKENS={CONTEXT_TOKENS} must be larger than MAX_TOKENS={MAX_TOKENS} (the response cap comes out of the same window)")


def prompt_token_budget() -> int:
    """Prompt tokens that fit the loaded context after reserving MAX_TOKENS for the reply and a 5 % estimate margin; 0 when CONTEXT_TOKENS is unset."""
    return int((CONTEXT_TOKENS - MAX_TOKENS) * 0.95) if CONTEXT_TOKENS else 0


# ── Spend controls (matter once LLM_BASE_URL points at a paid cloud endpoint) ──
# The main loop is otherwise unbounded (MAX_STEPS=0) and issues up to 6 completions
# per decision step, each carrying a screenshot + history — free against local LM
# Studio, real money against OpenAI/OpenRouter. These caps end the run cleanly (same
# path as MAX_STEPS) once hit. 0 = unlimited.
#   MAX_LLM_CALLS: stop after this many chat-completion API calls.
#   TOKEN_BUDGET:  stop once cumulative (prompt+completion) tokens reach this.
MAX_LLM_CALLS     = _env_int("MAX_LLM_CALLS", 0, minimum=0)
TOKEN_BUDGET      = _env_int("TOKEN_BUDGET", 0, minimum=0)

# ── Operational guardrails (keep a long run from hanging) ──────────────────────
# LLM_TIMEOUT: per chat-completion request timeout in seconds. A local model can
# degrade catastrophically on a marathon run — a single call ballooned to 3+ HOURS
# in an 11-hour eval, which no step/spend cap could stop (they're checked BETWEEN
# steps). This bounds any one call; a timed-out call raises and counts against the
# consecutive-error budget, so a persistently-hung endpoint ends the run cleanly.
# 0 = no timeout.
LLM_TIMEOUT       = _env_float("LLM_TIMEOUT", 180, minimum=0.0)
# LLM_RETRIES: how many times one chat-completion call is retried through a transient failure (connection reset, timeout, rate limit, 5xx) before the run's error budget is
#   charged — exponential backoff 2, 4, 8 … 60 s (about four minutes at the default 8). 0 = no retries (the old behaviour).
LLM_RETRIES       = _env_int("LLM_RETRIES", 8, minimum=0)
# MAX_WALL_SECONDS: hard wall-clock cap on a whole run (checked each step). Belt-and-
# suspenders alongside LLM_TIMEOUT so an unattended run can't burn hours. 0 = unlimited.
MAX_WALL_SECONDS  = _env_float("MAX_WALL_SECONDS", 0.0, minimum=0.0)


# ── Paths ─────────────────────────────────────────────────────────────────────
SAVE_DIR          = Path(os.path.expanduser(os.getenv("SAVE_DIR") or PROJECT_ROOT / "saves"))      # where save_state(slot) writes slot_N.ss1; override to isolate a run (the live suite does, #466)
JOURNAL_PATH      = PROJECT_ROOT / "logs" / "battles.jsonl"
PROGRESS_PATH     = PROJECT_ROOT / "logs" / "progress.json"
# PER_SAVE_JOURNALS: loading a save (START_FROM_SAVE) or a state (START_FROM_STATE / RESUME) selects the journal that belongs to it (logs/journals/<save>/) instead of the one
#   global logs/progress.json + logs/battles.jsonl, so an old fixture never inherits the milestones of a newer run. "false" = the old single global journal.
PER_SAVE_JOURNALS = os.getenv("PER_SAVE_JOURNALS", "true").strip().lower() not in ("0", "false", "no", "off")
# Screenshot frame path. Default to a PER-PROCESS temp dir, not a fixed name in the
# shared temp dir: a predictable /tmp path lets another user pre-plant a symlink the
# native writer would follow/truncate (CWE-379), and two concurrent runs would clobber
# each other's frames (run B's screenshot fed to run A's model). #67
# The dir is created lazily on the first screenshot (not at import) and removed at
# exit — but only when we created it ourselves; a user-supplied SCREENSHOT_PATH is
# returned as-is and never deleted.
_SCREENSHOT_DIR = None


class _ScreenshotPath:
    """str()-/fspath()-compatible handle to the screenshot PNG.

    Resolves to the real path on first use, so importing config never creates a
    temp dir (USE_VISION=false runs and every import would otherwise leak one).
    """

    def __init__(self, explicit):
        self._explicit = explicit

    def _resolve(self):
        global _SCREENSHOT_DIR
        if self._explicit:
            return self._explicit
        if _SCREENSHOT_DIR is None:
            _SCREENSHOT_DIR = tempfile.mkdtemp(prefix="agent-indigo-")
            atexit.register(shutil.rmtree, _SCREENSHOT_DIR, ignore_errors=True)
        return str(Path(_SCREENSHOT_DIR) / "frame.png")

    def __str__(self):
        return self._resolve()

    def __fspath__(self):
        return self._resolve()

    def __repr__(self):
        return repr(self._resolve())


SCREENSHOT_PATH   = _ScreenshotPath(os.getenv("SCREENSHOT_PATH"))
