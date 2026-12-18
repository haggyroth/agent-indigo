# Two Hall of Fame playthroughs, compared (December 2026)

The first side-by-side of the two playthroughs that cleared the game from a new game: **gemma4:31b** (Charmander, 19-24 Nov) and **deepseek-v4.1-flash** (Bulbasaur, 30 Nov-15 Dec). Method and definitions are in [../performance-metrics.md](../performance-metrics.md); every number below is in the generated table, [hall-of-fame-comparison.md](hall-of-fame-comparison.md) (`python -m tools.playthrough_report`).

**Read this first.** These are two single playthroughs on different harness versions (v0.31.2+342 and v0.34.0+98, 367 commits apart), and gemma played with vision on while deepseek was text-only. The gaps below belong to that whole combination, not to the model alone, and there is no variance estimate. The conclusions that survive that are the ones where the gap is large and the mechanism is visible in the logs.

## Where each playthrough came from

Neither clear is one run: gemma is 42 resumed runs (linear; its 3,575 battle outcomes equal the final journal's battle count), deepseek is 50 runs of which 35 are the surviving chain and 15 are dead branches (resumed from older checkpoints; 28.5M tokens, about $2 of list price). deepseek's clear is in run `20261215-194354`: its log shows the Champion's last battle ending and the run carrying on from the overworld afterwards. That run logged no `hall_of_fame` event (probably because the credits handling was only fixed later, #559), which is why the clear segment is named in the manifest rather than detected.

## Scorecard

| Pillar | gemma4:31b | deepseek-v4.1-flash |
|---|---:|---:|
| Outcome (25%) | 100 | 100 |
| Battle (20%) | 46.9 | 52.1 |
| Judgement (20%) | 62.6 | 90.5 |
| Efficiency (15%) | 57.6 | 78.2 |
| Cost (10%) | 35.3 | 49.4 |
| Team (10%) | 54.8 | 55.2 |
| **Composite** | **64.5** | **75.7** |

The composite gap (11 points) is mostly judgement (5.6 points) and efficiency (3.1), with cost adding 1.4. Battle adds 1.0; team and outcome are a wash.

## What the logs support

**deepseek wasted far fewer calls.** 0 empty LLM rounds against gemma's 719 (5% of its calls returned nothing); 0.46 calls per 100 sat inside identical-call loops against 2.11; refusals 3.4% against 3.9%. It also used about 43% fewer LLM calls to clear (8,198 against 14,440) and 37% fewer tokens (102M against 161M), with a better prompt-cache hit rate (84% against 64%). List-price dollars are about $6 against $13, but both are mostly estimated from token counts, so the ratio is the claim, not the figures.

**deepseek wins more fights it should win, and picks better moves.** Trainer win rate 91% against 80%; 0.14 own faints per decisive battle against 0.23; 33% of damaging moves super effective against 27%. The type-chart share is low for both: about two damaging moves in three were not super effective.

**But it whites out more, and it clears with a weaker team.** Blackouts per 100 trainer battles are 9.2 against 6.0, and it whited out inside the Elite Four rooms 16 times before the Champion fell (gemma 14). Its clearing party averaged level 65.5 against gemma's 69.7. The League is where both playthroughs spend their failures: 14 and 16 whiteouts is a shared weak spot, and neither model is "bad at the League" more than the other. This is the place where a harness gate (a level bar, a heal-stock check) would pay off most.

**Both hit the same wall in `walk_to`.** The top refusals for both are `No walkable path…` and `Stopped at (x,y) while heading to…` (gemma 148 together, deepseek 82), far ahead of anything else. That points at the tool's ergonomics, not at either model. It is the cheapest thing in this report to improve.

**Pace.** deepseek reached badges 1-6 in fewer calls than gemma at every badge (for example badge 5 at 2,924 calls against 4,642). Its badge-7 time jumps 11.8 hours with only about 380 more calls between badges 6 and 7: wall-clock includes pauses, so hours are not scored.

## What it does not support

- That deepseek is a better *model*. Newer harness, no vision, a different starter, a different run of the game's luck.
- Anything from the story-beat counts (19 against 13): the harness records different beats per version.
- Anything from the team pillar. The two scores differ by 0.4.

## Suggested next steps

1. **Run both models on one commit and one fixture** (the `elite_four` eval from `league_door.ss1`, several trials each) to separate model from harness. The scorer already takes any run directories; only a manifest entry is needed.
2. **Look at `walk_to` failures** (`python -m tools.analyze_run <run> --top 10` on any long segment lists them with the call that caused each).
3. **Add a level/heal-stock advisory before the League** if the whiteout counts hold up on a second playthrough.
