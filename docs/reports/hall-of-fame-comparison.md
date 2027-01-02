# Playthrough comparison

Scores are 0-100 per pillar (anchors in `tools/playthrough_report.py`, definitions in `docs/performance-metrics.md`); the composite is the weighted mean of the pillars `outcome 25%, battle 20%, judgement 20%, efficiency 15%, cost 10%, team 10%`.

## Scorecard

| Pillar | gemma4:31b (Charmander) | deepseek-v4.1-flash (Bulbasaur) | beam (Charmander) |
|---|---:|---:|---:|
| Outcome (25%) | 100 | 100 | 100 |
| Battle (20%) | 46.8 | 52 | 28.2 |
| Judgement (20%) | 62.6 | 90.5 | 91.5 |
| Efficiency (15%) | 57.6 | 78.2 | 51.4 |
| Cost (10%) | 35.3 | 49.4 | 26.5 |
| Team (10%) | 54.8 | 55.2 | 65.9 |
| **Composite** | **64.5** | **75.7** | **65.9** |

## Setup

| | gemma4:31b (Charmander) | deepseek-v4.1-flash (Bulbasaur) | beam (Charmander) |
|---|---|---|---|
| Model | gemma4:31b-cloud | deepseek-v4.1-flash:1017-cloud | beam:cloud |
| Vision | on | off | off |
| Temperature | 0.6 | 0.6 | 0.6 |
| Harness at the clear (`git describe`) | v0.31.2-342-gc507467 | v0.34.0-98-g41683c4 | v0.36.3 |
| Started | 2026-11-19 23:10:53 | 2026-11-30 23:12:00 | 2026-12-31 02:51:47 |
| Segments (kept / dead / total) | 42 / 0 / 42 | 35 / 15 / 50 | 7 / 0 / 7 |

## Outcome

| Metric | gemma4:31b (Charmander) | deepseek-v4.1-flash (Bulbasaur) | beam (Charmander) |
|---|---:|---:|---:|
| Cleared the game | yes | yes | yes |
| Badges | 8 | 8 | 8 |
| Elite Four / Champion whiteouts before the clear | 14 | 16 | 62 |
| Story beats recorded (harness-dependent: not ranked) | 19 | 13 | 21 |

## Effort

| Metric | gemma4:31b (Charmander) | deepseek-v4.1-flash (Bulbasaur) | beam (Charmander) |
|---|---:|---:|---:|
| Decision steps to clear | 2,729 | 1,355 | 2,962 |
| Steps vs the scripted chain (1,937) | 1.41× | 0.7× | 1.53× |
| LLM calls | 14,440 | 8,198 | 17,585 |
| Wall-clock hours (endpoint latency included) | 17.7 | 30.67 | 24.81 |
| LLM calls per step | 5.29 | 6.05 | 5.94 |
| Wall-clock seconds per LLM call | 4.4 | 13.5 | 5.1 |

## Cost

| Metric | gemma4:31b (Charmander) | deepseek-v4.1-flash (Bulbasaur) | beam (Charmander) |
|---|---:|---:|---:|
| Tokens (prompt + completion) | 160.7M | 102.0M | 213.0M |
| Prompt-cache hit rate | 63.7% | 83.9% | 84.5% |
| Dollars to clear (list price; mostly estimated) | $13.36 | $6.16 | $9.41 |
| Dollars including dead branches | $13.36 | $8.10 | $9.41 |
| Dead-branch segments (resumed from an older checkpoint) | 0 | 15 | 0 |
| Tokens spent on dead branches | 0.0M | 28.5M | 0.0M |

## Battle

| Metric | gemma4:31b (Charmander) | deepseek-v4.1-flash (Bulbasaur) | beam (Charmander) |
|---|---:|---:|---:|
| Trainer win rate (won / (won + lost)) | 79.9% | 91.1% | 83.4% |
| Own faints per decisive battle | 0.23 | 0.14 | 0.25 |
| Blackouts | 22 | 29 | 68 |
| Blackouts per 100 trainer battles | 5.96 | 9.18 | 16.83 |
| Super-effective share of damaging moves | 26.5% | 32.5% | 24.0% |
| Resisted / immune share of damaging moves | 8.1% | 13.1% | 17.1% |
| Wins that left under 25% HP | 3.4% | 4.4% | 3.1% |

## Judgement

| Metric | gemma4:31b (Charmander) | deepseek-v4.1-flash (Bulbasaur) | beam (Charmander) |
|---|---:|---:|---:|
| Tool refusals per call | 3.9% | 3.4% | 5.1% |
| Calls inside identical-call loops per 100 | 2.11 | 0.46 | 0.19 |
| read_game_state per 100 calls | 3.9 | 7.9 | 0.9 |
| Empty LLM rounds | 719 | 0 | 117 |
| Raw press_button / walk_to share of calls | 5.7% | 5.0% | 8.8% |

## Team

| Metric | gemma4:31b (Charmander) | deepseek-v4.1-flash (Bulbasaur) | beam (Charmander) |
|---|---:|---:|---:|
| Average level of the clearing party | 69.7 | 65.5 | 70.2 |
| Distinct types in the clearing party | 7 | 8 | 8 |
| Pokédex species owned (end of journal) | n/a | 54 | 47 |
| Catches | 48 | 38 | 39 |
| Evolutions | 12 | 11 | 11 |

## Pace: cumulative LLM calls (and hours) when each badge landed

| Badge | gemma4:31b (Charmander) | deepseek-v4.1-flash (Bulbasaur) | beam (Charmander) |
|---|---:|---:|---:|
| 1 | 647 (0.7 h) | 242 (0.6 h) | 699 (0.7 h) |
| 2 | 2,969 (3.3 h) | 630 (1.8 h) | 2,799 (2.0 h) |
| 3 | 3,382 (4.5 h) | 828 (2.1 h) | 3,151 (2.2 h) |
| 4 | 3,474 (4.9 h) | 1,132 (3.0 h) | 3,871 (2.7 h) |
| 5 | 4,642 (7.8 h) | 2,924 (5.9 h) | 5,339 (3.6 h) |
| 6 | 4,817 (8.3 h) | 3,127 (6.3 h) | 5,695 (4.0 h) |
| 7 | 5,237 (9.4 h) | 3,509 (18.1 h) | 5,958 (4.2 h) |
| 8 | 5,814 (10.4 h) | 3,931 (18.8 h) | 6,038 (4.2 h) |
| Clear | 14,434 (17.7 h) | 8,198 (30.7 h) | 17,584 (24.8 h) |

## What the tools said no to (top refusals)

**gemma4:31b (Charmander)**

- 101× `No walkable path from (#,#) to (#,#) — the target may be blocked or off this map.` (walk_to 101)
- 47× `Stopped at (#,#) while heading to (#,#).` (walk_to 47)
- 16× `Can't get to Fuchsia City yet: Route # is open water south of Pallet — you need Surf. (Before the next leg: team gap — nobody on the team ca` (go_to 16)
- 16× `Victory Road has no Pokémon Center and the Bag has nothing to heal with — push on to the Indigo Plateau Center (quest('victory_road') resume` (heal 16)
- 13× `On the way to a Pokémon Center to heal: Heading to the Pokémon Center (#, #): stuck at (#, #) (No walkable path from (#,#) to (#,#) — the ta` (heal 13)
- 12× `Couldn't get away (the escape failed or the foe is faster) — try flee_battle again, or use_move to fight.` (flee_battle 12)

**deepseek-v4.1-flash (Bulbasaur)**

- 51× `Stopped at (#,#) while heading to (#,#).` (walk_to 51)
- 31× `No walkable path from (#,#) to (#,#) — the target may be blocked or off this map.` (walk_to 31)
- 13× `You can't switch — you're trapped by Mean Look / Spider Web / Block (it holds you until the foe is gone). Keep attacking (or heal with an it` (switch_pokemon 13)
- 11× `You can't catch a trainer's Pokémon — only wild ones. Win with use_move.` (catch 11)
- 9× `Couldn't get away (the escape failed or the foe is faster) — try flee_battle again, or use_move to fight.` (flee_battle 9)
- 7× `Can't run from a trainer battle — win it or switch Pokémon.` (flee_battle 7)

**beam (Charmander)**

- 258× `Stopped at (#,#) while heading to (#,#).` (walk_to 258)
- 163× `No walkable path from (#,#) to (#,#) — the way is blocked. Why: no ground on this map joins it to where you stand.` (walk_to 163)
- 32× `Not ready for quest('elite_four') — and this one cannot be skipped: your best Pokémon is L# (L# recommended). It means five back-to-back fig` (quest 32)
- 31× `Stopped at (#,#) while heading to (#,#). Why: someone or something stands on (#,#) itself, so nobody else can.` (walk_to 31)
- 21× `A wild Rattata L# (HP #/#) started at Route # while grinding. Fisty knows: Scratch, Leer, Low Kick. Training Fisty to L#: it leads, so it ea` (grind 21)
- 18× `Not ready for quest('elite_four') — and this one cannot be skipped: your best Pokémon is L# (L# recommended); only # of your team is L#+ (# ` (quest 18)

## Party at the clear

- **gemma4:31b (Charmander)**: Raichu L74, Wigglytuff L69, Dugtrio L69, Lapras L69, Pidgeot L68, Charizard L69
- **deepseek-v4.1-flash (Bulbasaur)**: Golem L71, Raichu L64, Venusaur L65, Machamp L65, Snorlax L64, Pidgeot L64
- **beam (Charmander)**: Snorlax L76, Golem L69, Pidgeot L68, Weepinbell L69, Charizard L70, Butterfree L69

## Reading this comparison

- **Model, harness and vision are not separated.** The playthroughs ran on different harness versions (see Setup: hundreds of commits apart) and gemma saw screenshots while the others ran text-only. A gap is that whole combination, not the model alone. Re-run them on one commit and one setting to isolate the model.
- **One playthrough each.** There is no variance estimate; a 5-point gap on any pillar is inside what a different seed could do. Use the raw rows, not the composite, to decide anything.
- **Steps are not comparable across harness versions** (a step is a decision tick; later skills do more per tick). LLM calls and tokens are the fairer effort measures, which is why the efficiency score uses both.
- **Dollars are list price.** Gemma ran on Ollama Cloud before per-call costs were recorded; its cost and deepseek's pre-2026-12-09 calls are estimated from the token counts at the peak rate, so they are upper bounds. beam has no price in `agent/pricing.py`: its dollars use Ollama's listed rates ($0.125 input, $0.015 cached, $0.40 output per million tokens), set through `PRICE_*` for the run.
- **Dead branches are not scored.** A segment resumed from an older checkpoint throws away its successors; that is an operator / harness event (a crash, a fix, a retry), so it is reported and excluded from the model's score. The deepseek playthrough's lineage is rebuilt from the journals' session counter; gemma predates them and is taken as linear (its 3,575 battle outcomes equal the final journal's `total_battles`); beam is taken as linear too (each of its 7 runs resumed from the one before).
- **League whiteouts** are counted from the run logs (a blackout while the player stands in an Elite Four room). The journal's `league_losses` counter is not used: gemma's reads 42 for 14 whiteouts.
