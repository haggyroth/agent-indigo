# Configuration

All settings are environment variables, read from `.env` (copy [`.env.example`](../.env.example)) or the shell. They are parsed once in [`config.py`](../config.py); numeric values are validated at startup, so a typo (`MAX_STEPS=200a`) or an out-of-range value stops the run with a message naming the variable.

Booleans accept `true`/`false`, `1`/`0`, `yes`/`no`, `on`/`off` (any case). A value that is not one of those, or an enum setting (`BATTLE_STYLE`, `LEAGUE_LOSS_RULE`, `LOG_LEVEL`) outside its choices, prints a warning naming the variable and uses the default.

## Emulator and starting point

| Variable | Default | Description |
|---|---|---|
| `ROM_PATH` | `~/mgba-http/Pokemon_LeafGreen.gba` | Path to your LeafGreen `.gba` (US v1.0, `AGB-BPGE`). The default folder name is historical — set your own path. |
| `START_NEW_GAME` | off | Boot to the title screen with no save; the model starts the game itself with `quest('new_game')`. Takes precedence over the two below. |
| `START_FROM_SAVE` | — | A battery `.sav` to load and "Continue" into. |
| `SAVE_IN_PLACE` | on | `python main.py` writes in-game saves (`save_game`) through to `START_FROM_SAVE`. Off = boot from a throw-away copy, the file is never touched. Evals, tests and scripted runs always use a copy. |
| `SAVE_DIR` | `saves/` | Where `save_state(slot)` writes `slot_N.ss1`. Point it elsewhere to isolate a run from your own slots (the live suite does). |
| `START_FROM_STATE` | — | An emulator state (`.ss*`) to load directly: instant, no title screen, no quest-log recap. Takes precedence over `START_FROM_SAVE`. |
| `RESUME` | — | `latest` (the newest checkpoint under `logs/runs/*/checkpoints/`) or a checkpoint `.ss1` path. Loaded as `START_FROM_STATE`, with the journal snapshot saved beside it. |
| `STARTER`, `PLAYER_NAME`, `RIVAL_NAME` | — (**the model chooses**) | New game only, **each on its own**. Every one you leave blank is the model's to choose — its starter (`bulbasaur`, `charmander` or `squirtle`), its own name, its rival's name (up to 7 letters); every one you set is yours (set only `STARTER=charmander` and the model still picks both names). The nicknames — the starter's, and later Lapras's — are the model's either way; the call's `nonick` declines them, and `quest('new_game defaults')` (scripted runs and tests) fills the blanks with `bulbasaur` / `RED` / `BLUE`. |

## Run control

| Variable | Default | Description |
|---|---|---|
| `RUN_MODE` | `hall_of_fame` | What kind of run. `hall_of_fame` = the story. `completionist` = the same as `RUN_GOAL=completion`, plus, on the way to the Hall of Fame: one to-do list (`quest('todo')`: areas, catches, quests, achievements, and what moving on would lose), and a Gym's trainers are fought before its Leader (asked once; the model can challenge anyway). `nuzlocke` = the story under [Nuzlocke rules](#nuzlocke-runs), enforced by the harness. Any other value stops startup, as does `RUN_GOAL=completion` together with another mode. |
| `NUZLOCKE_DUPES` | `true` | Nuzlocke only: a species whose evolution line is already caught does not use up the area (and cannot be caught there). |
| `NUZLOCKE_SHINY` | `true` | Nuzlocke only: a shiny may always be caught. |
| `NUZLOCKE_LEVEL_CAP` | `false` | Nuzlocke only: no Pokémon above the next Gym Leader's strongest (the Champion's after eight badges) may go into that fight; `grind(level)` above the cap is refused. |
| `NUZLOCKE_BATTLE_ITEMS` | `true` | Nuzlocke only: `false` = no Bag items in battle except Poké Balls. |
| `RUN_GOAL` | `hall_of_fame` | When a run is done. `hall_of_fame` = the Hall of Fame is recorded (bounded runs, evals). `completion` = keep playing past it until the completion target is reached (all 151 Kanto species, 171 in the National Pokédex, every side quest, every sweep area cleared and every RetroAchievements achievement except five that hang on luck or a very long grind (triple 7s, the record Magikarp and Heracross, Mystery Gift and the top of every VS Seeker ladder) and two no script can earn (171 species without an external trade, which needs breeding, and the Togepi egg); whatever can no longer be had is reported, not waited for) — or a budget (`MAX_STEPS`, `TOKEN_BUDGET`, `MAX_WALL_SECONDS`, …) ends the run. After the Hall of Fame the observation carries a POST-GAME line (information only). The end record has `post_game_steps` and `dex_owned`. |
| `MAX_STEPS` | `0` | Stop after N decision steps (`0` = until interrupted). |
| `MAX_LLM_CALLS` | `0` | Stop after N chat-completion calls (`0` = unlimited). |
| `TOKEN_BUDGET` | `0` | Stop once cumulative prompt + completion tokens reach this (`0` = unlimited). |
| `PRICE_INPUT_PER_M` / `PRICE_OUTPUT_PER_M` / `PRICE_CACHED_PER_M` | unset | Dollars per million tokens, for the `cost=` in the end-of-run summary. Unset: Ollama Cloud models use the published table, a local endpoint is free, anything else shows `n/a`. Set input and output together; cached defaults to the input rate ([models](models.md#cost-and-spend-controls)). |
| `MAX_WALL_SECONDS` | `0` | Hard wall-clock cap on the whole run, checked each step (`0` = unlimited). |
| `CHECKPOINT_EVERY` | `20` | Save an emulator checkpoint (and a journal snapshot) every N decision ticks and on every new badge; `0` = off. (The final state a run leaves when it ends or is cancelled is written either way.) |
| `PER_SAVE_JOURNALS` | `true` | Give every save/state its own journal under `logs/journals/`. `false` = one global `logs/progress.json`. See [memory and logs](memory-and-logs.md). |
| `BATTLE_STYLE` | `shift` | The in-game *Battle Style* option, written every step. `shift` = after a trainer's Pokémon faints the game asks "Will you change POKéMON?" — a **free** switch; `set` = no prompt; blank = leave the save's value. |
| `LEAGUE_LOSS_RULE` | `advise` | Optional rule that raises the Elite Four's recommended levels after each loss in the League (`off` also disables the story beats' loss wall — a whiteout inside Silph Co. / the Hideout / the Tower / the Mansion raises that beat's bar 2 levels per loss): `advise` (tell the model once per loss, then let it decide), `wall` (refuse until the raised levels are met), `off`. The base level shortfall is always a wall. |
| `LEAGUE_LOSS_BUMP` | `2` | Levels added to the recommended levels per League loss. |
| `USE_RUNNING_SHOES` | `true` | Hold B outdoors once the Running Shoes are owned (twice the speed); `false` = always walk. |
| `IV_PEEK_BEFORE_CATCH` | `false` | Show a wild Pokémon's IV quality before the catch. Off because a human player has no such readout in Gen III; turn on only for selective-catching experiments (runs are not comparable with it on). |

## Trade partner

For `trade_evolve` and `link_trade` ([the trade partner](../README.md#the-trade-partner)). Both need the link module (`python -m game._mgba_link_build`).

| Variable | Default | Description |
|---|---|---|
| `PARTNER_STATE` | `saves/partner/partner_counter.ss1` | The LeafGreen partner: a state at a Pokémon Center 2F counter. Absolute path (`~` is not expanded). |
| `PARTNER_FIRERED_DIR` | `saves/partner/` | Folder holding the FireRed partner states, `partner_firered_<group>.ss1` (`link_trade` only). Absolute path (`~` is not expanded). |
| `FIRERED_ROM_PATH` | `~/mgba-http/Pokemon_FireRed.gba` | Your own FireRed ROM (`link_trade` only). |

## Model and endpoint

| Variable | Default | Description |
|---|---|---|
| `LLM_BASE_URL` | `http://localhost:1234/v1` | Any OpenAI-compatible endpoint: LM Studio, Ollama (`http://localhost:11434/v1`), OpenAI, OpenRouter, … (`LM_STUDIO_BASE` is honoured as a fallback.) |
| `LLM_API_KEY` | `lm-studio` | Provider key for a cloud endpoint; a placeholder locally. `OPENAI_API_KEY` is only used as a fallback when the endpoint really is `api.openai.com` — one provider's key is never sent to another. |
| `MODEL_NAME` | `qwen/qwen2.5-14b-instruct` | The model id your endpoint serves. Must support tool calling. |
| `TEMPERATURE` | `0.6` | Sampling temperature. |
| `MAX_TOKENS` | `4096` | Cap on the response. `prompt + MAX_TOKENS` must fit the model's *loaded* context window. |
| `CONTEXT_TOKENS` | `0` | The model's *loaded* context window (LM Studio shows it). When set, the history is trimmed by estimated tokens so `prompt + MAX_TOKENS` fits (5 % margin; must be larger than `MAX_TOKENS`). `0` = unknown: the client learns a ceiling from the first context-overflow error instead. |
| `ENABLE_THINKING` | `false` | `true` shows the reasoning of models that expose `reasoning_content` / `<think>` tokens while the agent runs. Any reasoning the server sends is written to the run log (`run.jsonl`) either way. |
| `USE_VISION` | `true` | Attach the screenshot to the model. `false` for text-only models or unstable vision; the text observation carries the key state either way. |
| `LLM_TIMEOUT` | `180` | Seconds allowed for one chat completion (`0` = none). A timed-out call counts against the consecutive-error budget. |
| `LLM_RETRIES` | `8` | Retries for a transient failure (connection reset, timeout, rate limit, 5xx) with 2 → 60 s exponential backoff (a `Retry-After` header is honoured), before the error budget is charged. `0` = none. A quota/billing 429, bad credentials (401/403/402) or an unknown model/URL (404) are never retried: the run ends at once with reason `llm_error`. A context-overflow 400 is answered by shrinking the request (images, then older turns, then the observation) and resending. |

See [models](models.md) for how to choose and size a model.

## Viewer and logging

| Variable | Default | Description |
|---|---|---|
| `SHOW_WINDOW` | `false` | Open a pygame window that renders the game (needs `pygame`). Close it or press `Esc` to stop cleanly. |
| `VIEWER_SCALE` | `3` | Window scale (240×160 × scale). |
| `VIEWER_FPS` | `120` | Playback pace cap (≈2× GBA speed); `0` = full emulator speed. |
| `LOG_LEVEL` | `events` | Terminal verbosity: `quiet` (milestones), `events` (+ every tool call), `debug` (+ observations and reasoning). |
| `STATUS_EVERY` | `25` | A one-line status (party, money, balls, tokens) every N ticks; `0` = off. |
| `SCREENSHOT_PATH` | per-process temp dir | Where the frame PNG is written each tick. The default is a private directory removed at exit (a predictable `/tmp` path would be a symlink hazard and clash between concurrent runs). |

## Build and test helpers

| Variable | Used by | Description |
|---|---|---|
| `MGBA_PREFIX` | `python -m game._mgba_build`, `python -m game._mgba_link_build` | Install prefix of libmgba **0.11 or newer** (default `/opt/homebrew`; see [getting started](getting-started.md#libmgba-011-or-newer)). |
| `LIVE_DIR` | live tests, `tools/live_suite.py` | Where the live-test fixtures live (default `saves/live/`). |
| `EVAL_START_SAVE` | `python -m evals` | The `.sav` the eval scenarios boot from. |
| `RUN_NAV_EVALS` | `tests/test_nav_scenarios.py` | `1` to enable the LLM-free navigation scenarios (they boot a real emulator). |
| `WORK_SAV` | `tools/make_live_fixtures.py` | The battery save fixtures are built from (default `work.sav` in `LIVE_DIR`). |
| `FIRERED_STATE` | `tools/make_live_fixtures.py --firered` | A FireRed state at the Cable Club counter, the base for the FireRed partner states (default `~/mgba-http/firered_trade_counter.ss0`). Set it in the shell. |
| `LINK_FAILURE_DIR` | `game/link.py` | Where a failed trade leaves its evidence (default `logs/link_failures/`). |
| `RA_USERNAME`, `RA_API_KEY` | `tools/gen_ra_set.py`, `tools/ra_sync.py` | RetroAchievements username and Web API key; on macOS the Keychain item `retroachievements` is read when they are unset. |

## Typical setups

```sh
# Local model in LM Studio, watch it play
MODEL_NAME=qwen/qwen3-14b ENABLE_THINKING=true SHOW_WINDOW=true python main.py

# Cloud model with a spend guard
LLM_BASE_URL=https://openrouter.ai/api/v1 LLM_API_KEY=sk-or-... MODEL_NAME=<provider id> \
  MAX_LLM_CALLS=2000 TOKEN_BUDGET=20000000 python main.py

# A fresh game — the model names itself, its rival, its starter and its Lapras
START_NEW_GAME=true python main.py

# …or you choose for it
START_NEW_GAME=true STARTER=squirtle PLAYER_NAME=ASH RIVAL_NAME=GARY python main.py

# Pick up a stopped run
RESUME=latest python main.py
```

## Exit status of `python main.py`

| code | meaning (`EpisodeResult.reason`) |
|---|---|
| `0` | the goal (`goal`), or a bound you asked for was reached: `max_steps`, `max_llm_calls`, `token_budget`, `max_wall` |
| `1` | the run broke: `stalled`, `error_budget`, `llm_error` (credentials / quota / unknown model) |
| `130` | interrupted (Ctrl-C) |

The stop reason is also in the run's `meta.json` and `run.jsonl` `end` record.

## Nuzlocke runs

`RUN_MODE=nuzlocke` starts from `START_NEW_GAME=true`, or resumes a Nuzlocke run (`RESUME=latest`). It cannot be switched on or off in the middle of a game.

The harness enforces these; the model is told them and makes every battle decision itself.

- Only the first wild Pokémon met in each area may be caught, counted from the first Poké Balls. An area is what the game's region map calls a place, so every floor of Mt. Moon is one area. No code flees or auto-fights a catchable encounter.
- Gifts and one-off static Pokémon (Snorlax, the legendaries, the roamer) use up no area.
- A fainted Pokémon is dead. `heal()` moves it to the graveyard (the last PC box) before the nurse, it cannot be withdrawn or revived, and Mom's free heal is not used.
- Every catch needs a nickname.
- A blackout ends the run (`nuzlocke_over`).
- `save_state`, `load_state` and `link_trade` are not offered.
- The Elite Four's level wall is advice (once), since deaths can put it out of reach.

For the traditional "set" battle style add `BATTLE_STYLE=set`.

The areas used and the deaths are kept in `logs/nuzlocke/<run id>.json`, apart from the journal and the checkpoints, so resuming an older checkpoint undoes neither. If that file is missing the run cannot be resumed.

Not handled: if every Pokémon that can learn a required HM is dead, the run is not detected as stuck. The level cap is checked at `challenge_leader`, the gym quests, `grind(level)` and the League's door, not when the Leader is talked to with button presses.
