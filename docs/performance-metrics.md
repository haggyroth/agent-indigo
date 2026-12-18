# Performance metrics: scoring a model's playthrough

`python -m tools.analyze_run` reads one run. A model's playthrough is dozens of them — it is stopped and resumed between the title screen and the Hall of Fame, and some of those runs are dead branches. `python -m tools.playthrough_report` stitches the runs of one playthrough together, measures it, and puts two or more side by side.

```fish
source .venv/bin/activate.fish
python -m tools.playthrough_report                      # the table for docs/reports/playthroughs.json
python -m tools.playthrough_report --json               # every number, for a spreadsheet or a diff
python -m tools.playthrough_report --out docs/reports/hall-of-fame-comparison.md
```

The first comparison, and what it found, is in [reports/hall-of-fame-2026-12.md](reports/hall-of-fame-2026-12.md).

## Adding a playthrough

Add an entry to [reports/playthroughs.json](reports/playthroughs.json):

| Field | Meaning |
|---|---|
| `name`, `label` | Id and the column heading |
| `model` | Exact `MODEL_NAME`. Only runs written by this model between `first` and `last` count, so an unrelated run in the window is ignored |
| `first`, `last` | Run directory names under `logs/runs/` (the new game's first run, and the run that cleared the game) |
| `clear_segment` | The run in which the League was beaten. Effort and cost are summed up to and including it, so post-game runs do not inflate them. Leave it out for a playthrough that did not clear |
| `journal` | The `progress.json` at the end of the playthrough (badges, dex, achievements). Falls back to the last run's own journal |
| `battles` | The battle journal (`battles.jsonl`) whose lines inside the playthrough's time window are used for move-choice quality |

Everything else is read from `logs/runs/<ts>/run.jsonl` and `meta.json`.

## What is measured

Six pillars, each 0-100, combined by weight into a composite. **The raw numbers are the report; the scores are an index for tracking one model over time and for ordering models at a glance.** Anchors are in `ANCHORS` at the top of the tool: a value at the first anchor scores 0, at the second scores 100, linear between (log scale for token and call counts). They are provisional — with two playthroughs they are a design, not a calibration — and changing one changes every score, so re-run old playthroughs after you do.

| Pillar (weight) | Raw metrics it is built from | Why |
|---|---|---|
| **Outcome** (25%) | Cleared the game; otherwise badges out of 60 | The point of a run. Binary on purpose: how *well* it cleared is the other pillars' job |
| **Battle** (20%) | Trainer win rate · own faints per decisive battle · blackouts per 100 trainer battles · Elite Four / Champion whiteouts before the clear · super-effective share of damaging moves | Whether the model plays fights well, and picks moves the type chart favours. Move quality comes from the battle journal against `knowledge/type_chart.py`; status moves are skipped |
| **Judgement** (20%) | Tool refusals per call · calls inside identical-call loops · `read_game_state` per 100 calls · empty LLM rounds | How often a tool had to say no, and how much of the call stream was wasted re-asking. A battle hand-off (`quest` stopping because a wild Pokémon appeared) is **not** a refusal |
| **Efficiency** (15%) | Decision steps relative to the model-free scripted chain (1,937) · LLM calls to clear | How much deliberation the clear took. Wall-clock is reported but not scored: it is endpoint latency and operator pauses |
| **Cost** (10%) | Prompt + completion tokens to clear | Dollars are shown (list price, mostly estimated) but not scored: they change when a provider changes its rate |
| **Team** (10%) | Average level of the party that clears · distinct types in it | What it cleared the game *with* |

Reported but never scored: prompt-cache hit rate, calls per step, raw `press_button`/`walk_to` share of calls (the harness wants skills used, not buttons), tool mix, the top tool refusals, pace (cumulative LLM calls and hours at each badge), dead-branch segments and their tokens, dex owned, catches, evolutions.

### Definitions that are easy to get wrong

- **Dead branch.** A run that was later abandoned because the operator resumed from an older checkpoint. Found from the journals' session counter (`session_count` at the end of each run): the clear's parent is the newest earlier run with one fewer session and no more battles, and so on back. Runs before per-save journals (2026-11-29) have none, so the chain is taken as linear. Dead branches cost real money but say nothing about the model, so they are reported and **not scored**.
- **League whiteout.** A `blackout` event while the player stood in an Elite Four or Champion room (`knowledge/league_rooms.py`), counted from the run logs. The journal's `league_losses` counter is not used: it was inflated by the credits bug (a gemma run reads 42 for 14 whiteouts).
- **Decisive battle.** A battle ending `won` or `lost` (fleeing and catching are neither).
- **Steps.** Decision ticks. A tick does more in later harness versions, so steps are not comparable across versions; LLM calls and tokens are.
- **The scripted floor.** `tools/scripted_run.py --chain` clears the game with no model in 1,937 steps ([live-ci.md](live-ci.md)). 1× is "as few decisions as code needs"; 8× or worse scores 0.

## What it cannot tell you

- **Model versus harness.** A playthrough is one model on one harness commit (the report's Setup table prints `git describe` at the clear, vision on/off, temperature). Two playthroughs on different commits differ by both. To isolate the model, run both from the same commit and the same fixture.
- **Variance.** One playthrough per model has no error bar; treat gaps of a few points as noise.
- **Whether a model is *good*.** Both anchors and weights are choices. Judge a model by the raw rows that matter to you; use the composite to notice a regression.

## Tests

`tests/test_playthrough_report.py` covers the lineage (forks, runs with no journal), the refusal / hand-off split, League whiteouts, battle outcome counting, move-effectiveness classification, the scaling and composite, timeline accumulation and the table renderer. It runs on small inline logs and needs no run directories.
