<p align="center">
  <img src="docs/assets/agent-indigo.png" alt="Agent Indigo — autonomous AI agent, libmgba core, Gen III WRAM decoding" width="100%">
</p>

<p align="center">
  <a href="https://github.com/haggyroth/agent-indigo/actions/workflows/ci.yml"><img src="https://github.com/haggyroth/agent-indigo/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="https://github.com/haggyroth/agent-indigo/releases"><img src="https://img.shields.io/github/v/release/haggyroth/agent-indigo" alt="Latest release"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue.svg" alt="MIT license"></a>
  <img src="https://img.shields.io/badge/python-3.11%E2%80%933.14-blue.svg" alt="Python 3.11–3.14">
</p>

**Agent Indigo is an autonomous AI agent that plays Pokémon LeafGreen.** It runs the game in an in-process emulator, reads the game's memory directly instead of scraping the screen, and lets a large language model make the decisions — which route to take, which move to use, who to switch in, when to heal — while tested Python code does the button-level work.

The harness covers the whole game: a new game, the eight gyms, Victory Road, the Elite Four and the Hall of Fame, and then the rest of what the game offers — side quests, the Sevii Islands, the legendaries, trades, the Pokédex. How far a real model gets depends on the model; the harness is built so that the part that is *not* the model's job is deterministic, tested and fast.

```text
   you  ──  python main.py  ──►  ┌─────────────────────────────────────────────────────────────┐
                                 │  observe        decide                act                   │
   LeafGreen ROM (yours)         │  ┌────────┐    ┌──────────────┐    ┌────────────────────┐   │
          │                      │  │ memory │──► │  LLM (tools) │──► │  skills            │   │
     libmgba (in-process) ◄──────┼──│ reader │    │  any OpenAI- │    │  go_to · use_move  │   │
          ▲                      │  └────────┘    │  compatible  │    │  catch · heal · …  │   │
          └────── button frames ─┼────────────────┴──────────────┴────┴────────────────────┘   │
                                 └─────────────────────────────────────────────────────────────┘
```

## What a run looks like

The terminal shows a live event stream (`LOG_LEVEL=events`, the default). This is an excerpt from a real run — clock times left out, a mid-game party on its way through Rock Tunnel:

```text
⚔ trainer battle Slowpoke L25 @ Rock Tunnel B1F
⚑ won vs Slowpoke L25
➜ trainer on the way to Lavender Town — handed to the model
⚔ trainer battle Oddish L22 @ Rock Tunnel B1F
⚑ won vs Bulbasaur L22
⬆ CHARMELEON reached L26
⬆ Sproutwell reached L26
✚ party healed at the Pokémon Center
⚔ wild Machop L16 @ Rock Tunnel 1F
🎯 CAUGHT Machop L16 — Named it 'Flexlord' (party full → PC box) · average (56%)
```

Each line is written by the harness from the game's memory and the skills' own results, not by the model. The model's own calls and the full observations go to `logs/runs/<timestamp>/run.jsonl` ([memory and logs](docs/memory-and-logs.md)).

## Why it exists

Most "LLM plays a game" projects hand the model raw button presses and a screenshot. That makes the model spend its budget on menu timing and pathfinding, and makes every run unrepeatable. Agent Indigo splits the job instead:

- **The model decides *what*.** A destination, a move, a Pokémon to send in, a quest to start.
- **Code decides *how*.** Each tool is a deterministic skill — A\* over the real tilemap, the exact menu cursor writes, outcomes verified by reading memory back — that either succeeds, or fails cleanly and tells the model why.
- **The harness supplies the context a player would have.** The foe's types and ability, which of the model's moves are super-effective or have *no effect*, what the next gym needs, what the team lacks, which Pokémon a trainer is about to send out. The model should never have to guess what the game already knows.
- **Information, never a wall** — with one deliberate exception. Side quests, missable deadlines and training advice are shown, not forced. The Elite Four's *level* bar is the only hard gate, because a loss resets the whole League.
- **The model plays the game.** Battles are never auto-played: skills end on any encounter and hand it back, so every fight is the model's decision.

That makes runs fast (~50× real time, headless), reproducible (deterministic frame stepping, checkpoints, per-save journals) and measurable (an eval harness scores real runs against goals).

## At a glance

| | |
|---|---|
| **Emulator** | [libmgba](https://mgba.io/) driven in-process through a small cffi binding — no GUI, no Lua, no network hop |
| **Observation** | Gen III RAM decoded directly: the XOR-encrypted party structs, badges, map, position, the battle structs, the script engine, the menu state, the Pokédex, the save block's flags |
| **Actions** | 43 high-level tools — navigation, battle, party and PC, shopping, quests for every story beat, HM field moves, trading, and more ([full list](docs/tools.md)) |
| **Story** | 54 quest beats — 22 on the road to the Elite Four and 32 optional (side quests and the post-game) — each a resumable driver or a state-aware plan |
| **Knowledge** | Maps, warps, shops, encounters, learnsets, gym teams, trainer flags and puzzle routes *generated from the [pokefirered](https://github.com/pret/pokefirered) decompilation* by the scripts in `tools/`, not remembered from another game version — and CI regenerates every table to prove the checked-in files still match |
| **Models** | Anything OpenAI-compatible **with tool calling** — LM Studio, Ollama or a cloud endpoint ([models](docs/models.md)) |
| **Memory** | Per-save long-term journal and battle journal; emulator checkpoints you can resume ([details](docs/memory-and-logs.md)) |
| **Quality** | About 2,250 hardware-free unit tests on Python 3.11–3.14, a live suite of about 400 tests against the real ROM that is a required check on every merge, a model-free end-to-end run, and a goal-based eval harness ([testing](docs/testing.md)) |

## Quickstart

You need Python 3.11+, a C compiler, [libmgba](https://mgba.io/) 0.11 or newer, a tool-calling LLM endpoint, and **your own legally obtained** Pokémon LeafGreen (US, v1.0) ROM — the repository contains none.

```sh
git clone https://github.com/haggyroth/agent-indigo.git
cd agent-indigo

python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

brew install mgba                  # libmgba 0.11 or newer (0.10, which many Linux distros ship, does not compile)
python -m game._mgba_build         # compiles the cffi binding

cp .env.example .env               # set ROM_PATH and MODEL_NAME (and LLM_BASE_URL / LLM_API_KEY for a cloud model)
python main.py
```

Check the binding before you spend a token: `python -c "from game.mgba_core import NativeMGBAClient as C; m=C(); print(m.get_game_title(), m.verify_connection())"` should print `POKEMON LEAF True`.

Start a brand-new game with `START_NEW_GAME=true python main.py`, or continue a cartridge save with `START_FROM_SAVE=path/to/game.sav`. Add `SHOW_WINDOW=true` (needs `pip install pygame`) to watch it play. The [getting-started guide](docs/getting-started.md) walks through every option, local vs cloud models, and troubleshooting.

> A real run writes in-game saves through to the `.sav` you started from (`SAVE_IN_PLACE`, on by default), so work on a copy if the original matters, or set `SAVE_IN_PLACE=false` to boot from a throw-away copy. Evals, tests and scripted runs always use a copy.

A cloud model spends real money: set `MAX_LLM_CALLS` / `TOKEN_BUDGET` first ([models](docs/models.md#cost-and-spend-controls)).

## Run modes

`RUN_MODE` in `.env` picks the kind of run.

| Mode | What it is |
|---|---|
| `hall_of_fame` (default) | The story, start to the Hall of Fame |
| `completionist` | Keeps playing until all 151 are caught (171 nationally), every side quest and area is done and every achievement is earned except those that hang on luck and two that need breeding or friendship. On the way, one to-do list (`quest('todo')`: areas, catches, quests, achievements and what moving on would lose), and a Gym's trainers are fought before its Leader |
| `nuzlocke` | The story under Nuzlocke rules, **enforced by the harness**: one catch per area, a fainted Pokémon is dead, every catch is nicknamed, a blackout ends the run, no save states. The battle decisions stay the model's |

```sh
RUN_MODE=nuzlocke START_NEW_GAME=true python main.py
```

Neither `completionist` nor `nuzlocke` has had a full run with a model yet. The rules and options are in [configuration](docs/configuration.md#nuzlocke-runs); the design, and what is not built, in [run modes](docs/run-modes-design.md).

## What the agent can do

| Area | Tools (examples) |
|---|---|
| **Navigate** | `go_to("Pewter City" / "Pokemon Center" / "Mart" / "Gym")` routes across map connections, doors and caves, flies when that is faster, and stops for anything worth the model's attention; `walk_to(x, y)`, `go_to_map(direction)`, `fly_to`, `use_hm` (Surf, Cut, Strength, Flash, Rock Smash), `fish` |
| **Battle** | `use_move`, `switch_pokemon`, `use_item`, `catch`, `flee_battle`, `safari`; the observation ranks moves by type effectiveness, STAB, immunities and foe abilities |
| **Build a team** | `team_report`, `inspect_pokemon` (IVs, nature, quality grade), `pc` (swap, deposit, withdraw), `reorder_party`, `teach_move`, `forget_move`, `tutor`, `daycare`, `give_item`, `rename_pokemon` |
| **Trade** | `trade_evolve` (Kadabra, Machoke, Graveler, Haunter) and `link_trade` (FireRed exclusives, the other starter / fossil / Hitmon lines, Eevee and Mew) run the game's own Cable Club against a scripted partner — see [the trade partner](#the-trade-partner) |
| **Keep going** | `heal`, `shop`, `grind(level)`, `pick_up_items`, `game_corner`, `save_game`, `save_state` |
| **Play the story** | `quest(...)` — every beat from Oak's parcel to the Champion as a resumable driver: gyms, S.S. Anne, Rocket Hideout, Silph Co., Pokémon Tower, Safari Zone, Victory Road, the League; plus side quests, area sweeps, rematches, the Fame Checker and `quest('achievements')` |
| **Recover** | `advance_dialog`, `close_menus`, `answer_prompt`, `open_menu`, `enter_name`, `read_game_state` |

Skills self-verify against memory, are resumable, and end on any encounter so the **model** plays every battle. The model is only offered the tools that fit the screen (about 1.2k tokens of tool schema in battle, about 4k on the overworld).

## Beyond the critical path

The aim is the whole game, not only the road to the Elite Four. What the harness tracks and drives, all of it information the model can act on or ignore:

- **Side quests with deadlines.** Optional beats are shown with their payoff, their gate and what can be lost — the S.S. Anne sails once you take Cut, the Rocket Hideout trainers vanish when Giovanni falls. `quest()` lists them; the League prep *advises* about the ones still open.
- **One to-do list** (completionist runs). `quest('todo')` puts what is open here, and what moving on would lose, in one place.
- **Area sweeps.** Every trainer, item ball and hidden item of every named area, read from the game's own flags — `quest('sweep <area>')`.
- **Post-game.** After the Hall of Fame: the National Pokédex, the Sevii Islands (the Seagallop ferry, the Network Machine, Berry Forest, Icefall Cave, the Tanoby Ruins, the move tutors), Mewtwo, Moltres, Zapdos and Articuno, the Trainer Tower, the second League run, VS Seeker rematches and the Fame Checker.
- **The Pokédex.** `quest('dex')` shows what is missing and where each species can be had, including NPC trades, fossils, the Safari Zone and the Game Corner.
- **RetroAchievements, tracked locally.** The 128 achievements of the LeafGreen set (781 points) are mapped to checks the agent reads from the game (124 of them), and `quest('achievements')` shows progress, what can still be lost and what is worth most. Unlocks print in the event stream as `🏆 Achievement Unlocked - 'Title' - description - N Points (M Points Total)`; the tracking is always on. This is local tracking only — Agent Indigo is not an RA client and nothing unlocks on the website, and the total is the agent's own count. `tools/ra_sync.py` can compare your account's real unlocks with a saved state, read-only.

## The trade partner

Some Pokémon only exist through trading: the four trade evolutions, the version exclusives of the other game, and the species one save cannot get. Agent Indigo gets them by running the game's **own Cable Club** against a scripted partner — a second emulator core joined to the first by a virtual link cable (libmgba's SIO lockstep, `game/link.py`). Only buttons are pressed; the link protocol, the trade and the evolution scene are the game's.

- `trade_evolve` trades a Pokémon to the partner, lets it evolve on the receiving side and brings it back.
- `link_trade` trades a Pokémon of yours for one this save cannot get: a FireRed exclusive (the list is generated from the decomp's encounter tables), the two starter lines and the fossil line you did not choose, the other Hitmon, Eevee (for the other stones) or Mew. With it, all 151 Kanto species are reachable. It needs **your own FireRed ROM** (`FIRERED_ROM_PATH`) and a partner state made by `python tools/make_live_fixtures.py --firered`.
- Setup: `python -m game._mgba_link_build` compiles the link module (run it again after an update that changes it); `python tools/make_live_fixtures.py --only partner_counter` makes the LeafGreen partner. Until those exist the tools say what is missing instead of failing. If a trade ever goes wrong, the game is put back to just before the link-up, and the failure keeps its evidence (a state and a screenshot per core, and the last key presses) under `logs/link_failures/`.

## Watching, resuming and measuring

- **Watch:** `SHOW_WINDOW=true` opens a live pygame view; `LOG_LEVEL=events|debug` controls the terminal stream.
- **Resume:** the agent writes an emulator checkpoint (plus a journal snapshot) every 20 ticks and on every badge — `RESUME=latest python main.py` picks up where a run stopped.
- **One journal per save:** loading a save or state selects the journal that belongs to it, so an old fixture never inherits the milestones of a newer run.
- **Run logs:** every run writes `logs/runs/<timestamp>/run.jsonl` — each LLM call, tool call, event and observation — which makes watched runs easy to mine for bugs (`python tools/analyze_run.py`). `python tools/prune_logs.py` trims the heavy files of old runs (dry run by default).
- **Count the presses:** every tool call's button presses and frames are recorded in `run.jsonl`, and `python tools/analyze_run.py` lists the tools and calls that cost the most; `python tools/trace_presses.py --fixture vermilion --tool shop --timeline` shows what each press of one driver did (a move, a turn, a bump into something, a key the game dropped).
- **Measure:** `python -m evals` scores the real agent loop against goals (reach a city, earn badges, clear the League, unlock achievements) with a step budget, and reports stuck-ratio, event statistics, achievements, calls and tokens.

## Testing without a model

Nothing in the test pipeline calls an LLM.

- **Unit tests** (about 2,250, hardware-free) run in CI on Python 3.11, 3.12, 3.13 and 3.14, and fail if any test skips for a missing dependency. Alongside them: a macOS job that compiles the native binding and imports libmgba, and a job that regenerates every decomp-derived table from `pret/pokefirered` and fails on any difference.
- **The live suite** (about 400 tests) replays real bugs against the real ROM from saved emulator states. It needs the ROM and local fixtures, so it cannot run in CI: `python tools/live_suite.py --changed origin/main --post-status` runs it (about 10 minutes on a 10-core Mac; about 25 with `--jobs 1`) and posts a `live-suite` commit status for the exact commit. `live-suite` is a **required check** on `main` — a PR that touches guarded code cannot merge until the status is posted, and the status refuses to post if anything was skipped or the tree is dirty. Fixtures are rebuilt from a starting save by `tools/make_live_fixtures.py` ([live CI](docs/live-ci.md)).
- **An end-to-end run without a model.** `python tools/scripted_run.py --goal clear --chain --state saves/live/route23_stuck.ss1` drives the real skills with a rule-based policy through the whole story chain. It reaches the Hall of Fame in 40–55 minutes of wall time, depending on machine load and on how many League fights it loses on the way (re-measured on v0.33.0, 2026-11-29). Where it stalls is where a model would too.
- **Evals** (`python -m evals`) run the real decision loop against goals when you do want to measure a model.

## Documentation

| | |
|---|---|
| [Getting started](docs/getting-started.md) | Install, ROM, models, first run, new game vs save, troubleshooting |
| [Architecture](docs/architecture.md) | The decision loop, observation, skills, the knowledge layer, module boundaries |
| [Configuration](docs/configuration.md) | Every environment variable |
| [Tools](docs/tools.md) | The generated tool table |
| [Models](docs/models.md) | Choosing a model, context sizing, spend controls |
| [Memory, journals and logs](docs/memory-and-logs.md) | Long-term memory, per-save journals, checkpoints, run logs |
| [Testing](docs/testing.md) · [Live CI](docs/live-ci.md) | Unit tests, the live suite, the eval harness · why the live suite is attested locally, and how |
| [Reference](docs/reference) | Gen III data structures, RAM map, game knowledge |
| [CLAUDE.md](CLAUDE.md) | The operational reference for AI coding assistants working in this repo |
| [CONTRIBUTING](CONTRIBUTING.md) · [CHANGELOG](CHANGELOG.md) · [Releases](https://github.com/haggyroth/agent-indigo/releases) | How to contribute · what changed and why · tagged versions |

## Project layout

```text
main.py            decision loop (build_runtime / run_episode)
config.py          settings from .env
agent/             LLM client, tool schemas, observation builder, skills/ (navigation, battle, quests, trading, …)
game/              libmgba binding, memory reader, tilemap + pathfinding, the two-core link, the RAM write allow-list, viewer
knowledge/         type chart, maps, shops, encounters, learnsets, gym teams, story beats, the RA set (much of it generated)
memory/            short-term, long-term and per-save journals, battle journal, checkpoints, run log
evals/             goals, scenarios and the runner (python -m evals)
tools/             data generators (from the decomp), the live-suite runner, fixture and scripted-run tools, RA import and sync
tests/             unit tests; tests/live/ replays real bugs against the real ROM
docs/              guides and reference
```

The layers do not reach into each other: `game/` never imports the LLM, `knowledge/` is pure data, `memory/` does no I/O beyond files — an AST test enforces it ([architecture](docs/architecture.md)).

## Responsible use

Agent Indigo is an independent research and hobby project. It is not affiliated with or endorsed by Nintendo, Game Freak, Creatures Inc., The Pokémon Company or RetroAchievements; *Pokémon* and *LeafGreen* are their trademarks. No ROM, save, save state or game asset is included or distributed — you must supply your own legally obtained copies (a FireRed ROM is needed only for `link_trade`). The agent only observes memory and sets menu cursors the way a D-pad would; it does not modify save data, stats, RNG or battle outcomes, and a runtime allow-list rejects any other memory write (see [architecture](docs/architecture.md#what-the-agent-writes-to-memory)). Credentials for the optional RetroAchievements tools stay in your environment or Keychain and are never printed, logged or committed.

## Acknowledgements

- [mGBA](https://mgba.io/) (MPL-2.0) — the emulator core.
- [pret/pokefirered](https://github.com/pret/pokefirered) — the decompilation the knowledge tables are generated from.
- [RetroAchievements](https://retroachievements.org/) — the achievement set that gives the completion work its checklist.
- The community RAM maps credited in [docs/reference/ram-map.md](docs/reference/ram-map.md).

## License

[MIT](LICENSE).
