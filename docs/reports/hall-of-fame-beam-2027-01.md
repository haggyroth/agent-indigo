# The beam Hall of Fame run (31 December 2026 to 1 January 2027)

A new game to the Hall of Fame with `beam:cloud` (Charmander), text only, temperature 0.6. The scores beside the other two playthroughs are in [hall-of-fame-comparison.md](hall-of-fame-comparison.md). The numbers here come from the run's `run.jsonl` files and its battle journal.

**Read this first.** One playthrough, on a newer harness (v0.36.2, then v0.36.3) than the other two. The run was paused once at the operator's request and stopped once on a harness bug.

## Shape of the run

24.8 hours, 2,962 steps, 17,585 model calls, 213M tokens, about $9.41 at Ollama's listed price, in seven resumed segments with no dead branches.

| Segment | Hours | What happened |
|---|---:|---|
| `20261231-025147` | 0.4 | New game |
| `20261231-031535` | 0.0 | Resumed and stopped again after 42 seconds |
| `20261231-031627` | 0.6 | Badge 1, paused in Mt. Moon |
| `20261231-154820` | 2.4 | Badges 2 to 4, stopped by the Cycling Road sign |
| `20261231-185229` | 6.2 | Badges 5 to 8, first trips into the League |
| `20270101-010708` | 14.3 | League attempts and levelling |
| `20270101-165812` | 0.8 | Cleared |

Badge 8 landed after 6,038 calls (4.2 hours), level with gemma. The other two thirds of the run went on the Elite Four.

The winning team: Snorlax L76, Charizard L70, Golem L69, Weepinbell L69, Butterfree L69, Pidgeot L68.

## Findings, largest cost first

### 1. The League was a money trap

62 League whiteouts are reported; one of them is a single whiteout logged twice, so 61. gemma had 14 and deepseek 16.

- A few levels after badge 8 the run had ¥44,630 and spent ¥43,000 on 9 Revives and 21 Hyper Potions. Levelling in Victory Road used them up before the first attempt; `heal()` drinks from the Bag there, mostly on 2F's east side, a short walk from a free Pokémon Center.
- The first attempt went in at top level 54 (team average 49) with ¥380 and no potions. The gate does warn about missing potions and Revives, but only once per session, and the next call goes ahead. Levels are the only hard bar.
- A whiteout costs about the top level × ¥120 (¥7,560 at L63). The first room pays about ¥5,400. A loss in the first or second room therefore leaves ¥0.
- The first 31 attempts all ended in the first or second room, with no potions to bring.
- The way out was levelling, far enough to reach the third and fourth rooms, whose prize money outlasted the whiteout.

Worth doing: repeat the supply warning after each whiteout, and stop Victory Road healing from spending the League stock where the Center is close.

### 2. Between League fights the model walked by hand

After a won fight it made about 17 calls that were not attacks before the next one started (94 room changes): 620 `walk_to`, 259 `press_button`, 98 `challenge_leader` and only 69 `quest`. That is roughly 1,600 calls, about 9% of the run. 368 of the run's 483 failed walks were in these rooms.

`challenge_leader` answers "You're not in a gym. go_to the gym first." there, which cannot be done in a sealed room. It should name `quest('elite_four')`.

### 3. `grind()` turned on the spot on Victory Road 2F

The watchdog stopped eight `grind()` calls within five minutes of the run, each after 4.2 minutes of game time, at (49,12) beside the exit.

Reproduced without a model. A single short press while facing another way only turns the player. `_wander_step` reads that as a blocked direction and tries the next one, which turns again, so it never moves. (49,12) is also a pocket whose only other neighbour is the exit, which pacing avoids. `agent/skills/long_tail.py` already allows for the turn-only press.

### 4. Long replies that produced nothing

51 replies ran to the 16,384-token limit with no text and no tool call (117 empty replies in all). Replies over 4,000 tokens were 32% of all output tokens and about 4 of the 25 hours. A lower output limit or less reasoning effort is worth testing for this model.

### 5. Smaller items

- `use_item("Potion")` was refused 71 times when the Bag held only stronger potions.
- The Cycling Road sign trap cost 170 calls. It is fixed in v0.36.3.
- The journal's League loss counter reads 57 against 61 in the logs.
- The report tool expects `logs/journals/run-<segment>` to hold that segment's journal, but a resumed run writes under the name of the run it resumed from. beam is unaffected (its chain is linear). deepseek's 35 kept / 15 dead split relies on it and has not been re-checked.

## Play

- **Judgement was the best of the three** (91.5): 0.19 calls per 100 in identical-call loops and 0.9 state polls per 100. One unknown tool name in 17,773 tool calls.
- **Battle was the weakest** (28.2), mostly from the League whiteouts. Super effective moves were 24% of damaging moves and resisted or immune ones 17%. A third of the resisted hits were Wing Attack and Aerial Ace into Onix and Geodude while levelling.
- **Team building was passive.** Weepinbell was never evolved, and Butterfree stayed in the League team.

## What this does not support

That beam is a better or worse model than the other two. The harness, the starter and the luck all differ, and there is one run of each.
