# Testing

There are three layers. Use the cheapest one that can catch the bug.

| Layer | Needs | What it proves | Run |
|---|---|---|---|
| **Unit tests** | nothing — no ROM, no emulator, no network | Decoders, rules, advice text, data tables, skill logic against fakes | `python -m pytest` (excludes `tests/live`) |
| **Live tests** | the compiled binding, your ROM, fixtures in `saves/live/` | Skills and quests actually work on the real game — each test replays a real bug | `python tools/live_suite.py` |
| **Evals** | a model endpoint + the ROM | A *real agent run* makes progress toward a goal | `python -m evals` |

## Unit tests

More than a thousand hardware-free tests cover the Gen III decoder, the state machine, the type chart and matchup maths, the event stream, journals and checkpoints, tool gating, the generated data tables (maps, tutors, shops, boulder floors, gates — they catch data drift), and the advice the observation gives the model.

```sh
pip install -r requirements-test.txt
python -m pytest            # unit tests
ruff check .                # lint (real-error rules: pyflakes + syntax)
```

CI runs the suite on Python 3.11–3.14 (and fails if any test skips for a missing dependency) and separately builds the native binding against libmgba on macOS ([`ci.yml`](../.github/workflows/ci.yml)). A test keeps the generated tool tables in `CLAUDE.md` and [tools.md](tools.md) current. Another (`tests/test_dependency_floors.py`) fails when the installed openai / pytest / ruff … is below the floor in `requirements*.txt` — CI resolves the latest versions on every run, so a stale local `.venv` would otherwise test (and attest the live suite) on older ones; fix it with `pip install -r requirements.txt -r requirements-test.txt --upgrade-strategy only-if-needed`.

## Live tests (`tests/live/`)

Each live test replays a bug found in a watched run against the **real ROM** through the in-process binding: load a fixture state, call the skill, assert on the game's memory. A bare `python -m pytest` does not collect them (`norecursedirs` in `pyproject.toml`); run them with `tools/live_suite.py` or an explicit `pytest tests/live`. They skip automatically when the binding, ROM or fixtures are missing, and a run with any skip is never attested. The suite is split by test across parallel pytest processes (`--jobs`), each with its own emulator, balanced by `tests/live/durations.json` (seconds per test from a reference run; a test missing from it is treated as quick). Regenerate it after the suite changes a lot: run `python -m pytest tests/live --junitxml=/tmp/live.xml`, then keep every test of 0.5 s or more, keyed `tests/live/<file>.py::<name>`.

```sh
python tools/live_suite.py                                       # everything, with a preflight and a summary
python tools/live_suite.py -k articuno                           # a subset (never attested)
python tools/live_suite.py --jobs 1                              # one process, as before (default: min(6, cores - 2) processes in parallel)
python tools/live_suite.py --changed origin/main --post-status   # only if the diff touches guarded code; then post the `live-suite` status for HEAD
```

The ROM and the ROM-derived fixtures can never be in the repository or in CI, so a pull request that touches *guarded* code (skills, `game/`, `main.py`, route and data modules) is attested by running the suite locally and posting a `live-suite` commit status; a gate workflow keeps that status honest (a new push resets it). The reasoning and the options considered are in [live-ci.md](live-ci.md); the fixtures are described in [`tests/live/README.md`](../tests/live/README.md).

## Evals (`python -m evals`)

Reading hundreds of log lines does not tell you whether a run made progress. The eval harness runs the **real agent loop** (`main.run_episode`) from a start state toward a goal with a step budget, in isolation (its own scratch journal, so a real save is never touched), and scores it: pass/fail, steps, event statistics (battles by outcome, level-ups), **stuck-ratio** (overworld ticks with no movement — the signature of a skill that cannot cross something), LLM calls and tokens.

```sh
python -m evals --list                # the scenarios
python -m evals                       # run all (needs a model endpoint + the ROM, like main.py)
python -m evals -s first_badge -v     # one scenario, streaming output
python -m evals first_badge -n 5      # one scenario, 5 trials -> a pass rate (the model samples at TEMPERATURE > 0)
python -m evals --strict              # exit 3 if any scenario was SKIPPED (fixture missing / start point would not load / goal already met at the start)
```

Every scenario also keeps the trace a real run does, in `logs/eval/runs/<timestamp>-<scenario>/` (`run.jsonl`: each tool call with its result, map, tile, button presses and frames, every LLM round, every game event; `meta.json`; checkpoint states); the path prints when the scenario starts and is in the scorecard as `run_log`. `python -m tools.analyze_run <directory>` (or `latest`) reads it: refusals, identical-call loops, and the movement section — border jitter between two maps, same-tool streaks (bag / menu loops), standing still, and travel calls that cost far more presses than their siblings. Output is line-buffered and a SIGTERM ends the episode cleanly, so a stopped eval keeps its log and its scorecard. Results print as a table and are written to `logs/eval/<timestamp>.json`, each with a `meta` block (model, temperature, `MAX_TOKENS`, vision, git SHA, ROM and fixture SHA-1, Python) so two runs can be compared. Exit status: `0` nothing failed · `1` a scenario FAILED · `2` unknown scenario · `3` `--strict` and something was SKIPPED. `stuck` is the share of ticks after a movement tool where the player (map and tile) has not moved. Scenarios live in [`evals/scenarios.py`](../evals/scenarios.py) — from `reach_viridian` and `first_badge` up to `elite_four` and `full_chain` (the whole story to the Hall of Fame; days of wall time with a real model, run by hand) — and goals (reach a map, earn N badges, hit a milestone) in [`evals/goals.py`](../evals/goals.py). A scenario can be marked `xfail=<issue>` to document a known failure; it flips to a loud **XPASS** the day the bug is fixed.

There is also a **tier-1** deterministic check that drives the navigation skills with *no LLM*, so a failure is unambiguously a pathfinding or routing bug. It boots a real emulator, so it is opt-in: `RUN_NAV_EVALS=1 python -m pytest tests/test_nav_scenarios.py`.

## Mining a watched run

```sh
python -m tools.analyze_run                    # the newest run under logs/runs: timeline, tool usage, refusals, loops, model behaviour
python -m tools.analyze_run 20261125-235411    # a run by name (or a directory / run.jsonl path)
python -m tools.analyze_run A --diff B         # two runs side by side (two models from the same fixture)
python -m tools.analyze_run A --json           # the numbers, for a scorecard
```

It answers the usual questions in one go: where the time went (seconds per tool, the slowest calls), which tool results were refusals (grouped by text, numbers blanked, with the tools that caused them — "unknown move", "can't switch", "trainer battle started"), runs of identical calls and how much of the stream is `read_game_state`, and the model's calls per step, tokens, cache hit rate and empty rounds.

When you watch a run and something looks off, `logs/runs/<timestamp>/run.jsonl` has everything: the observation the model saw, its tool calls, and the results. The usual loop is: find the pattern in the log (refused calls, repeated results, contradictory advice), reproduce it in a unit test if it is logic, or a live test if it needs the real ROM, then fix it. Most of the live suite exists because of that loop.

## Button presses

Drivers press real buttons, so wasted presses show up as awkward play (walking into a counter, mashing A through a fade). Two tools make that measurable:

- **`game/press_trace.py` / `tools/trace_presses.py`** run one tool from a saved state and record every press: the button, the map / position / facing / context before and after, a screen fingerprint, and the frames. Each press is a `move`, a `turn` (Gen III: the first press toward a new direction only turns), a `bump` (same facing, nothing changed), a `noop` (a key the game dropped) or an `act`. `--timeline` prints the compressed story. It reads memory passively: never call a driver's own liveness probes from instrumentation (`choice_live`, `_buy_list_interactive` tap Down / Up themselves and contaminate the trace).
- **`run.jsonl`** records `presses` and `frames` on every `tool` record; `python tools/analyze_run.py` shows the cost per tool and the costliest calls.

`tests/live/test_press_budgets_live.py` pins the savings of the 2026-11-29 audit (a Mart visit never walks into its counter, a heal at the counter is about a dozen presses, a save has no cursor probes); the budgets sit a little above today's cost.

