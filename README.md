<p align="center">
  <img src="docs/assets/agent-indigo.png" alt="Agent Indigo — autonomous AI agent, libmgba core, Gen III WRAM decoding" width="100%">
</p>

<p align="center">
  <a href="https://github.com/haggyroth/agent-indigo/actions/workflows/ci.yml"><img src="https://github.com/haggyroth/agent-indigo/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="https://github.com/haggyroth/agent-indigo/releases"><img src="https://img.shields.io/github/v/release/haggyroth/agent-indigo" alt="Latest release"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue.svg" alt="MIT license"></a>
  <img src="https://img.shields.io/badge/python-3.11%E2%80%933.14-blue.svg" alt="Python 3.11–3.14">
</p>

**Agent Indigo is an LLM agent that plays Pokémon LeafGreen.** The game runs in an emulator inside the Python process. The harness reads the game's memory instead of the screen, tells a language model what a player would know, and carries out what the model picks: where to go, which move to use, who to send in, when to heal.

The model plays the game. Code does the button presses.

<p align="center">
  <img src="docs/assets/battle-turn.gif" alt="One real turn: Venusaur uses Razor Leaf on Koga's Muk" width="480">
</p>

That is one tool call, `use_move("Razor Leaf")`, against Koga in Fuchsia Gym. This is what the model was given to decide it, built by the harness from memory for that exact frame (wrapped here for reading):

```text
Context: IN_BATTLE | Badges: 4/8 | Active: Venusaur L40 HP=71/126 (healthy)
| You are battling GYM LEADER Koga of Fuchsia City (Poison-type gym, Soul Badge). Their team: 3 of 4 Pokémon still standing.
| Their team: Koga: Koffing L37, Muk L39, Koffing L37, Weezing L43 | their attacks are Poison/Normal | hit them with Ground (4/4), Psychic (4/4)
| watch for Self-Destruct (Koffing: self-destructs); Smokescreen (Koffing: lowers accuracy); Toxic (Koffing: badly poisons)
| Opponent: MUK [Poison]
| Your moves: [1]Strength[Normal/Phys ×1 PP:0 NO PP]  [2]Razor Leaf[Grass/Spec ×0.5 weak STAB PP:23]
              [3]Giga Drain[Grass/Spec ×0.5 weak STAB PP:3]  [4]Vine Whip[Grass/Spec ×0.5 weak STAB PP:10]
| Party vs Muk [Poison] (FAINTED ones cannot be switched in): 1 SandyClaws(Sandslash) FAINTED · 2 Big Nap(Snorlax) FAINTED
  · 3 Bulby(Venusaur) ACTIVE 71/126 — Giga Drain ×0.5, takes ×1, outspeeds · 4 Gusty(Pidgeotto) FAINTED · 5 Nibbles(Raticate) FAINTED · 6 Zapper(Raichu) FAINTED
| Battle boosters in the bag: X Defend (+1 Defense stage); each costs your turn …
| Stat changes (-6 to +6) — foe: Defense +6, evasion +6. | Opponent HP: 71/130 (L39) | TRAINER battle — you cannot flee; win or switch.
| Pos: (7,14) Map: Fuchsia City Gym | EXITS (doors / stairs that work): (7,21) → Fuchsia City [outside]. …
| → Your turn: decide the best next action and call a tool NOW
```

And this is what the tool answered:

```text
Used Razor Leaf. [foe Muk 54/130; yours 71/126] Still in battle — call use_move again (do NOT press A or wait).
```

## Screens from the game

| | | |
|:---:|:---:|:---:|
| <img src="docs/assets/shot-overworld.png" alt="Outside the Cerulean City Pokémon Center" width="260"><br>Travel: `go_to("Cerulean City")` | <img src="docs/assets/shot-gym-battle.png" alt="Venusaur against Muk in Fuchsia Gym" width="260"><br>Gym Leaders: `challenge_leader` | <img src="docs/assets/shot-double-battle.png" alt="A two-on-two battle against Nidoking and Nidoqueen" width="260"><br>Double battles, one choice per Pokémon |
| <img src="docs/assets/shot-boulder-puzzle.png" alt="Boulders and holes in the Seafoam Islands" width="260"><br>Boulder puzzles, solved by code | <img src="docs/assets/shot-champion.png" alt="Pidgeot against the Champion's Blastoise" width="260"><br>The Champion | <img src="docs/assets/shot-hall-of-fame.png" alt="The Hall of Fame screen with the winning team" width="260"><br>The Hall of Fame |

Frames from saved states of real runs and test fixtures, rendered by the emulator at 2×.

## How it works

```mermaid
flowchart LR
    ROM[("LeafGreen ROM<br>(yours)")] --> EMU["libmgba<br>in-process"]
    EMU -->|"RAM"| READ["memory reader<br>party · battle · map · flags"]
    READ --> OBS["observation<br>memory + game knowledge"]
    OBS --> LLM{{"LLM<br>any OpenAI-compatible<br>endpoint with tools"}}
    LLM -->|"tool call"| SKILL["skills<br>deterministic code"]
    SKILL -->|"buttons"| EMU
    SKILL -->|"verified result"| LLM
```

Most "an LLM plays a game" projects hand the model a screenshot and a D-pad, so it spends its budget on menu timing and pathfinding. Agent Indigo splits the job:

- **The model decides what.** A destination, a move, a Pokémon, a quest.
- **Code decides how.** Each tool is a skill: A\* over the real tilemap, menu driving, outcomes checked by reading memory back. It succeeds, or stops and says why and what to call instead.
- **The harness supplies what a player would know.** The foe's types and ability, which moves are super effective or do nothing, catch odds per ball, what the next Gym needs, which Pokémon a trainer sends out next.
- **Advice, not walls, with a few exceptions** where a mistake is expensive or permanent (see [what the harness refuses](#what-the-harness-refuses)).
- **Battles go to the model.** A trip, a `grind` or a quest ends on an encounter and hands it over. Automatic fighting exists only when the model asks for it (`auto_trainers` on `go_to` or `quest`); `grind` fights nothing by itself. The one exception to "an encounter comes back" is a `heal()` trip, which runs from wild Pokémon (never a shiny).

The emulator is headless and runs far faster than real time, so the wait in a run is the model, not the game.

## Quickstart

You need:

- Python 3.11 or newer and a C compiler
- **[libmgba](https://mgba.io/) 0.11 or newer** (0.10, which many Linux distributions ship, does not compile; see [getting started](docs/getting-started.md#libmgba-011-or-newer))
- a model endpoint that supports **tool calling** (LM Studio, Ollama or a cloud provider)
- **your own, legally obtained** Pokémon LeafGreen ROM (US v1.0). This repository contains no ROM.

```sh
git clone https://github.com/haggyroth/agent-indigo.git
cd agent-indigo

python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

brew install mgba               # libmgba 0.11 or newer
python -m game._mgba_build      # compiles the emulator binding (add MGBA_PREFIX=… if libmgba is elsewhere)

cp .env.example .env            # set ROM_PATH and MODEL_NAME (plus LLM_BASE_URL / LLM_API_KEY for a cloud model)
python main.py
```

Check the binding before spending a token:

```sh
python -c "from game.mgba_core import NativeMGBAClient as C; m=C(); print(m.get_game_title(), m.verify_connection())"
```

It should print `POKEMON LEAF True`.

| To | Run |
|---|---|
| Start a new game | `START_NEW_GAME=true python main.py` |
| Continue a cartridge save | `START_FROM_SAVE=path/to/game.sav python main.py` |
| Resume the last run | `RESUME=latest python main.py` |
| Watch it play | add `SHOW_WINDOW=true` (needs `pip install pygame`) |

> [!IMPORTANT]
> A real run writes in-game saves back to the `.sav` it started from (`SAVE_IN_PLACE`, on by default). Work on a copy, or set `SAVE_IN_PLACE=false`. A cloud model costs real money: set `MAX_LLM_CALLS` or `TOKEN_BUDGET` first ([spend controls](docs/models.md#cost-and-spend-controls)).

## Run modes

`RUN_MODE` in `.env` picks the kind of run.

| Mode | What it is |
|---|---|
| `hall_of_fame` (default) | The story, from the title screen or a save to the Hall of Fame |
| `completionist` | Keeps playing: all 151 Kanto species, 171 in the National Pokédex, every side quest and area, and every achievement that does not hang on luck, breeding or friendship. One to-do list (`quest('todo')`) shows what is open here and what moving on would lose |
| `nuzlocke` | The story under Nuzlocke rules, **enforced by the harness**: one catch per area, a fainted Pokémon is dead, every catch is nicknamed, a blackout ends the run, no save states |

Neither `completionist` nor `nuzlocke` has had a full run with a model yet. Rules and options: [configuration](docs/configuration.md#nuzlocke-runs). Design and known gaps: [run modes](docs/run-modes-design.md).

## What the model can do

43 high-level tools, offered by context: 11 in battle (about 1.3k tokens of schema), 37 on the overworld (about 5k), all of them on menus and dialogue screens. Full table: [docs/tools.md](docs/tools.md).

| Area | Tools |
|---|---|
| **Travel** | `go_to` (routes over maps, doors and caves; uses Fly, Teleport, Dig, an Escape Rope or a Repel when that saves the walk), `walk_to`, `go_to_map`, `fly_to`, `use_hm` (Surf, Cut, Strength, Rock Smash, Flash, Waterfall), `fish` |
| **Battle** | `use_move`, `switch_pokemon`, `use_item`, `catch`, `flee_battle`, `safari` |
| **Team** | `team_report`, `inspect_pokemon`, `pc`, `reorder_party`, `teach_move`, `forget_move`, `tutor`, `daycare`, `give_item`, `rename_pokemon` |
| **Trade** | `trade_evolve`, `link_trade` |
| **Upkeep** | `heal`, `shop`, `grind`, `pick_up_items`, `game_corner`, `save_game`, `save_state`, `load_state` |
| **Story** | `quest`, `challenge_leader`, `record_milestone` |
| **Screens** | `advance_dialog`, `answer_prompt`, `open_menu`, `close_menus`, `enter_name`, `press_button`, `wait_frames`, `read_game_state` |

`quest()` covers 54 quest beats — 22 on the road to the Elite Four and 32 optional (side quests and the post-game). Almost every beat has a resumable driver: the eight Gyms, S.S. Anne, Rocket Hideout, Pokémon Tower, the Safari Zone, Silph Co., Victory Road, the League, the Sevii Islands, the legendaries and the Trainer Tower. It also runs errands that are not beats: `sweep <area>`, `hunt <species>`, `rematch`, `dex`, `achievements`, `fame`, `trade`, `fossil`, `legend_balls` and more.

### What the harness tracks

- **Area sweeps.** Every trainer, item ball and hidden item in each named area, read from the game's own flags.
- **The Pokédex.** What is missing and where each species comes from, including NPC trades, fossils, the Safari Zone and the Game Corner.
- **Missables.** Side quests are shown with their payoff and what can be lost.
- **RetroAchievements, locally.** The 128 achievements (781 points) of the LeafGreen set are each mapped to a check against game state (nine are best-effort). Unlocks print in the event stream. This is not an RA client: nothing unlocks on the website. `tools/ra_sync.py` can compare your account's real unlocks with a saved state, read-only.

### What the harness refuses

| Refusal | Why |
|---|---|
| Entering the League under-levelled (best L54, five at L46+) | A loss resets all five fights. Advice only in a Nuzlocke |
| Walking back into a story dungeon that already beat you, under a raised level bar | The same team loses the same fight. `LEAGUE_LOSS_RULE=off` turns this off |
| Challenging a one-time legendary without a Master Ball or 30 Ultra Balls' worth | Running out of balls loses it for good |
| Victory Road without Fly, on the first way through | There is no way home from it |

`LEAGUE_LOSS_RULE=advise` (the default) also raises the League's recommended levels after each loss and says so once.

## How far a model has got

Three playthroughs have gone from a new game to the Hall of Fame: **gemma4:31b**, **deepseek-v4.1-flash** and **beam**, all through Ollama. They are single runs on different harness versions, one with vision and two without, so read the gaps as "that whole setup", not "that model". The numbers are in the [generated comparison](docs/reports/hall-of-fame-comparison.md); the write-ups are the [first comparison](docs/reports/hall-of-fame-2026-12.md) and the [beam run](docs/reports/hall-of-fame-beam-2027-01.md).

| | gemma4:31b | deepseek-v4.1-flash | beam |
|---|---:|---:|---:|
| Model calls to clear | 14,440 | 8,198 | 17,585 |
| Tokens (prompt + completion) | 160.7M | 102.0M | 213.0M |
| Trainer win rate | 79.9% | 91.1% | 83.4% |
| Elite Four / Champion whiteouts before the clear | 14 | 16 | 62 |

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/chart-pace-dark.svg">
  <img src="docs/assets/chart-pace-light.svg" alt="Cumulative model calls when each badge landed: gemma4 needed 14,434 to clear, deepseek 8,198, beam 17,584" width="760">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/chart-scorecard-dark.svg">
  <img src="docs/assets/chart-scorecard-light.svg" alt="Scores by pillar; composite 64.5 for gemma4, 75.7 for deepseek and 65.9 for beam" width="760">
</picture>

The score definitions are in [performance metrics](docs/performance-metrics.md).

## Watching, resuming and measuring

The terminal shows a live event stream (`LOG_LEVEL=events`, the default). Lines from a real run, shortened, with some left out:

```text
➜ arrived at Cinnabar Island Gym (Blaine)
⚔ trainer battle Growlithe L42 @ Cinnabar Island Gym
💥 Big Nap fainted
⬆ SandyClaws reached L40
⚑ won vs Arcanine L47
🏅 Volcano Badge #7 — beat Blaine!
🏆 Achievement Unlocked - 'The Fiery Town of Burning Desire' - Defeat Blaine on Cinnabar Island … - 10 Points
✚ party healed at the Pokémon Center
🌿 flew to Celadon City
```

- **Resume.** An emulator checkpoint and a journal snapshot are written every 20 ticks, on every badge and when a run ends.
- **One journal per save.** A save or state gets its own long-term memory, so an old save never inherits a newer run's milestones.
- **Run logs.** `logs/runs/<timestamp>/run.jsonl` holds every model call, tool call, event and observation. `python -m tools.analyze_run` summarises one; `python -m tools.playthrough_report` scores whole playthroughs.
- **Evals.** `python -m evals` runs the real decision loop against goals with a step budget and writes a scorecard.

## The trade partner

Some Pokémon exist only through trading. Agent Indigo runs the game's **own Cable Club** against a scripted partner: a second emulator core joined to the first by a virtual link cable (`game/link.py`). Only buttons are pressed.

- `trade_evolve` sends a Kadabra, Machoke, Graveler or Haunter across, lets it evolve and brings it back.
- `link_trade` trades a spare for something this save cannot get: a FireRed exclusive, the starter or fossil line you did not choose, the other Hitmon, Eevee or Mew. It needs your own FireRed ROM (`FIRERED_ROM_PATH`).

Setup: `python -m game._mgba_link_build`, then `python tools/make_live_fixtures.py --only partner_counter` (and `--firered` for `link_trade`). Until then the tools say what is missing. A failed trade is rolled back to before the link-up, with evidence under `logs/link_failures/`.

## Testing

Nothing in the tests calls a model. There are about 2,500 hardware-free unit tests, and a live suite of about 470 tests against the real ROM.

| Layer | What it covers |
|---|---|
| **Unit tests** (about 2,500 hardware-free) | Run in CI on Python 3.11, 3.12, 3.13 and 3.14, and fail if a test skips for a missing dependency. CI also builds the binding on macOS and regenerates every decomp-derived table to prove the checked-in files match |
| **Live suite** (about 470 tests) | Replays real bugs on the real ROM from saved states. It needs the ROM, so it runs on a developer machine: the live suite (about 470 tests) posts a `live-suite` commit status, a **required check** on `main` |
| **Scripted run** | `tools/scripted_run.py --goal clear --chain` drives the real skills with a rule-based policy and no model, through the story to the Hall of Fame |
| **Evals** | Measure a model: `python -m evals --list` |

See [testing](docs/testing.md) and [live CI](docs/live-ci.md).

## Project layout

```text
main.py       decision loop (build_runtime / run_episode)
config.py     settings from .env
agent/        LLM client, tool schemas, observation builder, skills/ (travel, battle, quests, trading, …)
game/         libmgba binding, memory reader, tilemap and pathfinding, link cable, RAM write allow-list, viewer
knowledge/    types, maps, shops, encounters, learnsets, gym teams, story beats (much of it generated)
memory/       short-term, long-term and per-save journals, battle journal, checkpoints, run log
evals/        goals, scenarios, runner
tools/        data generators, live-suite runner, fixtures, log analysis, RetroAchievements sync
tests/        unit tests; tests/live/ runs on the real ROM
docs/         guides and reference
```

Much of `knowledge/` is generated from the [pokefirered](https://github.com/pret/pokefirered) decompilation by `tools/gen_*.py`, so it describes this game and not a remembered one. The layers stay apart (`game/` never calls the model, `knowledge/` does no I/O), and a test enforces it.

## Documentation

| | |
|---|---|
| [Getting started](docs/getting-started.md) | Install, ROM, models, first run, troubleshooting |
| [Architecture](docs/architecture.md) | Decision loop, observation, skills, knowledge layer, boundaries |
| [Configuration](docs/configuration.md) | Every environment variable |
| [Tools](docs/tools.md) | The generated tool table |
| [Models](docs/models.md) | Choosing a model, context sizing, spend controls |
| [Memory, journals and logs](docs/memory-and-logs.md) | What is remembered, checkpoints, run logs |
| [Testing](docs/testing.md) · [Live CI](docs/live-ci.md) | The test layers · why the live suite is attested locally |
| [Performance metrics](docs/performance-metrics.md) | Scoring and comparing playthroughs |
| [Reference](docs/reference) | Gen III data structures, RAM map, game knowledge |
| [CLAUDE.md](CLAUDE.md) · [CONTRIBUTING](CONTRIBUTING.md) · [CHANGELOG](CHANGELOG.md) | For AI coding assistants · how to contribute · what changed |

## Responsible use

Agent Indigo is an independent hobby and research project. It is not affiliated with or endorsed by Nintendo, Game Freak, Creatures Inc., The Pokémon Company or RetroAchievements; *Pokémon* and *LeafGreen* are their trademarks, and the game images above are theirs. No ROM, save or save state is included: you supply your own legally obtained copies.

The agent reads memory and writes only menu cursors, a Mart menu's list pointer and the battle-style option; a runtime allow-list rejects any other write, so it does not change save data, stats, RNG or battle outcomes ([details](docs/architecture.md#what-the-agent-writes-to-memory)). Credentials for the optional RetroAchievements tools stay in your environment or Keychain.

## Acknowledgements

- [mGBA](https://mgba.io/) (MPL-2.0), the emulator core
- [pret/pokefirered](https://github.com/pret/pokefirered), the decompilation the knowledge tables come from
- [RetroAchievements](https://retroachievements.org/), whose set gives completion runs their checklist
- The community RAM maps credited in [docs/reference/ram-map.md](docs/reference/ram-map.md)

## License

[MIT](LICENSE).
