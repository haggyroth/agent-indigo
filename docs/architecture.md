# Architecture

Agent Indigo is a loop of **observe → decide → act**, with a strict split of responsibilities: the language model chooses *intent*, deterministic code performs it and reports back.

```text
 LeafGreen ROM
      │
 libmgba 0.11+ (brew) ──cffi──► game/_mgba_native      in-process, headless, ~50× real time
      │                       game/mgba_core.py       NativeMGBAClient: read8/16/32, readrange, buttons, frames, states
      │
 game/memory_reader.py        decodes WRAM: party (XOR-decrypted), badges, map, position, battle structs, context
      │
 agent/observation.py         turns memory + knowledge into the text the model reads each tick
      │
 agent/lm_studio_client.py    OpenAI-compatible chat loop: up to 6 tool-call rounds per step, then re-observe
      │
 agent/skills/*               the tools: navigation, battle, party/PC, shopping, quests, HM moves, …
      │
 libmgba (buttons, frames)    ◄── skills press buttons, step frames, then VERIFY the result from memory
```

## The decision loop

`main.build_runtime()` loads the ROM and the requested start point (new game, `.sav`, state or checkpoint), selects the [journal](memory-and-logs.md) that belongs to it, and builds the runtime. `main.run_episode()` then repeats:

1. **Read state** — `LeafGreenReader.read_state()` decodes memory into a `GameState` (party, badges, map, position, context) and a `StateDiff` against the last tick.
2. **Build the observation** — one compact text block (plus an optional screenshot): context, location, the party, what changed, and — depending on the situation — a battle brief, shopping/readiness notes, area guidance, loop warnings.
3. **Ask the model** — the system prompt (rebuilt from long-term memory) plus recent history go to any OpenAI-compatible endpoint with the tool schemas that fit the screen. The model may chain up to six tool calls before control returns to the loop.
4. **Execute tools** — each tool is a skill (below). Results come back as short text the model can act on.
5. **Bookkeeping** — events, battle records, badge/milestone progress, blackout handling, checkpoints, the run log, goal and budget checks.

The loop is the same code the eval harness uses (`run_episode(goal=…)`), so scored runs and real runs cannot diverge.

### Context detection

`gMain.callback2` — the game's live "current screen" dispatcher — decides what the model is looking at: `OVERWORLD`, `IN_BATTLE`, `DIALOG_OPEN`, `IN_MENU`, `TRANSITIONING`. On the field, the game's own running tasks say whether a menu is open and its script status whether someone is talking; flags that merely *look* like menu state (one lingers after a menu closes, another is set whenever the player cannot move) are not trusted, so the agent does not see phantom menus. The addresses are authoritative in `game/constants.py`; the hard-won ones are listed in [CLAUDE.md](../CLAUDE.md#memory-addresses--context-detection).

## Skills, not button presses

Every tool is a **skill**: deterministic code that takes an intent, drives the emulator, and verifies the outcome in memory. Skills are mixins on the `AgentClient` in `agent/skills/`:

| Area | Examples |
|---|---|
| Navigation (`nav.py`, `overworld.py`) | `go_to`, `walk_to`, `go_to_map`, `grind` — A* over the real tilemap, BFS over a generated map graph, ledges, NPCs, doors, caves, HM obstacles |
| Battle (`battle.py`, `movelearn.py`, `evolution.py`) | `use_move`, `switch_pokemon`, `use_item`, `catch`, `flee_battle`, `safari`, level-up and evolution prompts |
| Party, PC & items (`party.py`, `pc.py`, `items.py`, `tmhm.py`, `menu.py`, `bike.py`) | `pc`, `reorder_party`, `inspect_pokemon`, `give_item`, `teach_move`, menus and prompts, the Bicycle |
| Services (`overworld.py`, `selling.py`, `services.py`, `tutor.py`, `deleter.py`, `gamecorner.py`, `linkpartner.py`) | `heal`, `shop`, `rename_pokemon`, `daycare`, `tutor`, `forget_move`, `game_corner`, `trade_evolve`, `link_trade` |
| Story quests (`newgame.py`, `quests.py`, `errands.py`, `gymquest.py`, `gyms.py`, `tower.py`, `hideout.py`, `silph.py`, `mansion.py`, `victory.py`, `league.py`) | `quest(name)` — the story chain, one resumable driver per beat |
| Side and post-game quests (`sevii.py`, `ferry.py`, `legends.py`, `legend_balls.py`, `safari.py`, `hunt.py`, `sweep.py`, `gifts.py`, `fossil.py`, `trade.py`, `ttower.py`, `rematch.py`, `fame.py`, `long_tail.py`) | the Sevii Islands, legendaries, the Safari Zone, hunting a species, area sweeps, one-off gifts, fossils, NPC trades, Trainer Tower, VS Seeker rematches, the Fame Checker |
| Field moves (`hm.py`, `fishing.py`) | `use_hm` (Surf, Cut, Strength, Flash, Rock Smash, Waterfall), `fish`; `fly_to` |

Design rules every skill follows:

- **Self-verifying.** A skill reads memory after acting (position changed, HP changed, the menu opened) and never assumes a button press worked.
- **Resumable and clean-failing.** When something blocks it, the skill stops and says what and why, plus the exact call that resumes — it never mashes buttons.
- **The model plays the battles.** An encounter (wild or trainer) ends `go_to` / `grind` / the quest tools and hands control to the model; there is no fight auto-play.
- **Tools fit the screen.** `tools_for(context)` offers 11 tools (about 1.3k tokens of schema) in battle and 37 (about 5k) on the overworld, and all 43 in ambiguous contexts.

The full list, generated from `agent/tools.py`, is in [tools.md](tools.md).

## What the harness does on its own

A few things happen without a tool call, because there is no decision in them or a wrong press would cost a run: a post-battle evolution scene is run to its end (A, never B), a stuck dialog or transition is tapped through (bounded), the League ending is played out, the Battle Style option is written, an owned Exp. Share moves to the lowest-level Pokémon, B is held once the player has the Running Shoes, and travel skills use Fly, Teleport, Dig, an Escape Rope or a Repel where that saves the walk. Everything else — every move in a fight, what to catch, where to go — is the model's call.

## Run modes

`RUN_MODE` picks `hall_of_fame`, `completionist` or `nuzlocke` (`knowledge/run_modes.py`); [configuration](configuration.md#run-control) has the options.

- **Completionist** adds information, never a wall: `knowledge/objectives.py` builds the to-do list from what `agent/objectives.py` reads out of the game. The one rule of order is that a Gym's trainers are fought before its Leader, and the model can challenge anyway.
- **Nuzlocke** is the one place the harness overrules the model on purpose. `knowledge/nuzlocke.py` holds the rules, `agent/nuzlocke.py` applies them in the skills (a refused catch, a dead Pokémon that cannot be switched in, tools that are not offered), and `memory/nuzlocke_ledger.py` keeps the areas used and the deaths apart from the journal, so loading a checkpoint cannot rewind them. Which moves to make is still the model's decision.

## The knowledge layer

`knowledge/` is pure data and string construction — no I/O. A large part is **generated from the [pokefirered](https://github.com/pret/pokefirered) decompilation** by the scripts in `tools/gen_*.py`, so it describes *this* game rather than a half-remembered version: the map graph with every warp, wild encounters, shop stock, learnsets, TM/HM compatibility, gym and trainer teams, puzzle tiles, boulder layouts, escape routes. The hand-written parts are the judgement calls: catch policy, team composition, readiness checks for each gym and the League, type matchups and immunities (including foe abilities such as Levitate), the system prompt.

The observation uses this layer to tell the model what matters *now*: the foe's types and ability, each of its moves annotated with effectiveness / STAB / "NO EFFECT", which teammate matches up best, the next gym's recommended level and what the team lacks, which Pokémon a trainer is about to send out, what to buy before the League.

## Module boundaries

These are intentional; do not cross them.

| Package | Does | Never does |
|---|---|---|
| `game/` | drives the emulator; decodes memory; tilemap, pathfinding, viewer | call the LLM; score anything |
| `agent/` | talks to the model; observation; skills (the only code that presses buttons) | touch the emulator except through skills / the client |
| `memory/` | journals, checkpoints, run log, short-term memory | network I/O |
| `knowledge/` | data and string building | any I/O |
| `evals/` | goals and scenarios are pure; only `runner.py` imports the heavy stack | — |

## What the agent writes to memory

The agent treats game RAM as read-only for observation: it does not touch save data, badges, stats, experience, RNG or battle outcomes. The only sanctioned writes are the **battle menu cursors** (the FIGHT move cursor and the action menu cursor, which also drives the Safari menu), which skills set to a target before pressing A — equivalent to navigating the menu with the D-pad, but deterministic; the **item-list pointer of a Mart menu**, cleared before opening one so a stale list cannot be read as open; and the in-game *Battle Style* option (`BATTLE_STYLE`, default `shift`, which makes the game offer a free switch after a trainer's Pokémon faints). `game/write_guard.py` is that list in code: any other write raises `WriteNotAllowed` (live tests opt out to stage scenes). The ROM itself is never modified.

## Observability

- **Events** (`agent/events.py`): every catch, KO, level-up, badge, battle result, heal and tool call is one compact terminal line and one `run.jsonl` record. Counters by outcome feed the end-of-run statistics.
- **Run log** (`memory/run_log.py`): `logs/runs/<ts>/run.jsonl` holds every LLM call, tool call, event and tick observation; a watchdog records stalls.
- **Failure shots** (`agent/failure_shots.py`): when a skill fails, a screenshot of what was on screen is saved with the run.
- **Eval scorecards** (`evals/`): pass/fail, steps, event statistics, stuck-ratio, calls and tokens — see [testing](testing.md).

There is no shaped reward: what a run *did* is read from the event stream, not from a score nothing consumes.
