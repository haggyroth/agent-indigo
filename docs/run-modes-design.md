# Run modes — design (2026-12-12)

Status: phases 0 and 1 are built (problems 2-3 and the Nuzlocke mode), except one full Nuzlocke run with a model. Phase 2 is built (problem 1, the objective list, the gym order rule, the pre-League sweeps); no completionist run with a model has been made. Phase 3 is built (problems 4-5: the Sevii drivers and hidden items); the post-game evals stay marked as expected to fail until a model run passes them. Phase 4 is not started.

Goal: pick the kind of run in `.env`. Today the only full run is "reach the Hall of Fame".

## Recommendation

- **Three modes, not four:** `RUN_MODE=hall_of_fame` (default), `completionist`, `nuzlocke`. COMPLETE and ACHIEVEMENT merge.
- **Build order:** mode plumbing → Nuzlocke → completionist. Nuzlocke reuses the story chain that already works; completionist depends on post-game play that has not been proven end to end.

## What exists today

| Piece | Where | State |
|---|---|---|
| `RUN_GOAL=hall_of_fame\|completion` | `config.py`, `main.py` | `completion` = Hall of Fame + 151 caught + every side quest |
| Post-game briefing | `knowledge/completion.py` | information only |
| Area tracking | `knowledge/sweeps.py`, `quest('sweep <area>')` | 33 areas: 409 trainers, 169 item balls, 106 hidden items |
| RetroAchievements checklist | `knowledge/ra_*.py`, `quest('achievements')` | 128 achievements, 124 have a check (26 of them only "probably") |
| Quest chain | `knowledge/story_beats.py` | 54 beats |
| FireRed exclusives, trade evolutions | `link_trade`, `trade_evolve` | works through a second emulator core |

## Why COMPLETE and ACHIEVEMENT are one mode

The achievement set already contains nearly everything in the COMPLETE definition:

| Achievement group | Count | Points |
|---|---|---|
| Area trainers and items | 33 | 228 |
| Gifts, trades, rival fights, tutors | 54 | 168 |
| Story | 22 | 163 |
| Catching | 8 | 110 |
| Trainer Tower, rematches, Fame Checker, second League | 7 | 95 |
| No automatic check yet | 4 | 17 |

The real difference is the Pokédex: COMPLETE says Kanto, the set asks for 171 species. So one engine with one checklist, reporting areas, Pokédex, quests and achievements.

**Nothing can be unlocked on retroachievements.org.** The agent is not an RA client, and the site's rules ban "TAS (tool-assisted speedrunning), bots, or complex scripting", including scripts that play large portions of a game with no human input ([rules](https://docs.retroachievements.org/guidelines/users/global-leaderboard-and-achievement-hunting-rules.html)). Keep tracking local, as now.

## Problems that exist today

1. **`RUN_GOAL=completion` can never finish.** It needs 151 caught. Mew is event-only, and one save gets one starter line, one fossil line, one of Hitmonlee / Hitmonchan and one Eeveelution. By my count the ceiling is 139 with today's partner (decision 2 fixes this).
2. **Gym sweeps can read as done when they were skipped.** Beating a Leader runs `set_gym_trainers` (decomp), which marks every unfought gym trainer as beaten. The "defeat every trainer in the Gym" checks then pass. Found by reading the script, not reproduced live.
3. **The post-game briefing is out of date.** It says Moltres and Mewtwo have no script; `agent/skills/legends.py` has both.

## Plumbing

- `RUN_MODE` in `.env`. A typo stops startup. `RUN_GOAL=completion` stays as an alias for `completionist`.
- One pure module, `knowledge/run_modes.py`, says per mode: system prompt block, goal, observation line, hidden tools, rule guards. No `if mode ==` scattered through the skills.
- The mode is stored in the journal. A Nuzlocke cannot be resumed under another mode, or entered mid-game; `hall_of_fame` and `completionist` differ only in where they stop, so a journal moves freely between them.
- `run.jsonl` and the eval scorecard record the mode.

## Nuzlocke

### Rules

| Rule | Default |
|---|---|
| Only the first wild encounter in each area may be caught (counted from the first Poké Balls) | on |
| A fainted Pokémon is dead and goes to a graveyard PC box | on |
| Every catch is nicknamed | on |
| A blackout ends the run | on |
| No `load_state` | on |
| Dupes clause (an owned line does not use up the area) | on, toggle |
| Shiny clause | on, toggle |
| Gifts and static encounters are free (they do not use up an area) | on |
| Set battle style, level cap, no items in battle | off, toggles |

Here the harness **enforces** the rules. That differs from the project's usual "information, never a wall", because a rule the model can break is not a Nuzlocke. Every battle decision stays with the model.

New pieces: an area table generated from the decomp's map sections, and a run ledger (areas used, deaths, identified by personality value).

### Traps in the current code

| Trap | Fix |
|---|---|
| `heal()` flees wild battles and `grind(auto_battles=N)` plays them, so either can silently burn an area's first encounter | a fresh area's encounter is recorded as soon as it is seen and always goes back to the model |
| A dead Pokémon is revived by a Pokémon Center | box it inside `heal()`, before it can fight; block Revives |
| Until it is boxed, a dead Pokémon looks hurt to the health checks that stop `go_to` | left as is: they ask for `heal()`, which buries it |
| The Elite Four level wall (best L54, five at L46+) may be unreachable after deaths | advise only in this mode |
| No living Pokémon can learn a needed HM | **not handled yet** (no softlock detection) |
| `RESUME` from an older checkpoint would undo a death | ledger is append-only and not part of the checkpoint snapshot |
| Battle and travel messages suggest `load_state(9)` to retry a catch | mode-specific text |

A Nuzlocke run must start from `START_NEW_GAME=true` or resume an earlier Nuzlocke run.

## Completionist

1. **A reachable target.** Add the missing lines and Mew to the partner, so 151 can be reached.
2. **One objective list.** Areas, Pokédex, quests and achievements in one place: what is open here, and what is lost by moving on (the set has 24 missable achievements).
3. **Order rules.** Fight a gym's trainers before its Leader.
4. **Sevii drivers** (built): One Island, Ruby, Sapphire, Network Machine, National Dex, Berry Forest, Icefall Cave and Tanoby Ruins each have a `quest()` script (`agent/skills/sevii.py`). Battles, and teaching HM07 Waterfall, stay with the model. The sweep also clears the four far islands and Cerulean Cave.
5. **Hidden items** (built): in this mode `pick_up_items` and `quest('sweep …')` take every one, read from the game's flags. The few underfoot need the Itemfinder, the Game Corner's coins the Coin Case. Other modes still take only the worthwhile ones.
6. **Long tail.** The roaming beast, the 4 achievements with no check, the Pokédex sources past Kanto.

Expect most of the effort and the bugs after the Hall of Fame: the `post_game_national_dex` eval has passed one model run, and `achievements_post_game_points` is still marked as expected to fail. A run like this is also many times longer, and costlier, than a story run.

## Phases

| # | Content | Done when |
|---|---|---|
| 0 | `RUN_MODE` plumbing, problems 2-3 (problem 1 goes with the partner work) | existing runs behave the same; tests pass |
| 1 | Nuzlocke: ledger, area table, guards | unit tests per rule; a live test for death → box and for a wipe; one full run |
| 2 | Completionist through the Hall of Fame: objective list, missables, gym order | every pre-League area clears from fixtures |
| 3 | Sevii drivers, hidden items | the post-game evals stop being expected failures |
| 4 | Long tail | checklist reaches its target |

## Decided (2026-12-12)

1. COMPLETE and ACHIEVEMENT are one mode.
2. The trade partner supplies the species one save cannot get, **Mew included**, so the target is all 151 (and the set's 171). No event needs emulating: the partner holds a Mew with the *fateful encounter* bit set. Without that bit the game refuses to trade a Mew (`trade.c`) and a Mew disobeys (`battle_util.c`). This lands with the completionist phases.
3. The Nuzlocke defaults above.
4. Nuzlocke first.
