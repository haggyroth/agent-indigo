# Running the live suite without shipping the ROM (#279)

`tests/live/` drives the **real ROM** through the in-process libmgba binding. The ROM and the ROM-derived fixtures (`saves/live/*.ss1`: they contain VRAM / palettes / OAM) can never be in the
repository or in CI, so those tests are skipped there and a refactor can break a quest with every check green. This document records the options looked at, what was built, and what is
left for the owner to decide.

## What exists today (merged with this change)

| piece | where | what it does |
|---|---|---|
| One-command run + summary | `python tools/live_suite.py` | preflight (ROM, `work.sav`, every fixture any live test file loads, the compiled binding), runs `tests/live`, prints `N passed, M failed, K skipped in T min`, lists failures, **refuses to call an all-skipped run green** |
| Run only when it matters | `--changed origin/main` | fetches the base, then exits 0 with "not needed" unless the diff touches *guarded* code: **everything except** docs, markdown, `.github/`, unit tests (`tests/test_*.py`), `pyproject.toml`, `requirements-test.txt` and non-runtime tools (`EXEMPT` in the script), so a new module is guarded by default (#470) |
| Attestation | `--post-status` | publishes a `live-suite` **commit status** on HEAD (success only for a full, non-empty, all-green run with **no skips**, from a **clean working tree**; `-k` subsets are refused) |
| Keeping the status honest | `.github/workflows/live-gate.yml` | on every PR: no guarded code → `live-suite = success ("not needed")`; guarded code → `pending` until a local run posts success **for that exact commit** (a new push resets it) |

Workflow for a PR that touches guarded code:

```bash
python tools/live_suite.py --changed origin/main --post-status     # runs the whole live suite; the status then covers the head commit
```

**Enforced:** `live-suite` is a *required* status check on `main` (set 2026-11-28, #470), next to the four CI checks. A PR that touches guarded code cannot merge until `python tools/live_suite.py --changed origin/main --post-status`
has posted `success` for its head commit; a PR that touches none gets `success` ("not needed") from the gate, so it is never blocked. A new push resets the status, so the run has to cover the final head. The branch is
not `enforce_admins`, so the owner can still bypass the check in an emergency (a broken live run that is not the PR's fault); do that knowingly and say why in the PR. To change it: Settings → Branches → `main` →
required status checks (or `gh api -X POST repos/<owner>/<repo>/branches/main/protection/required_status_checks/contexts --input -` with `["live-suite"]`).

## Options considered

| option | verdict | why |
|---|---|---|
| Commit the ROM, or an encrypted copy as a secret | **no** | it is distributing a copyrighted ROM to GitHub; "encrypted" does not change that |
| Self-hosted runner on a developer Mac | possible, **risky on a public repo** | full fidelity and automatic, but GitHub warns against self-hosted runners for public repos: a fork PR's workflow code runs on the Mac. Only safe with `pull_request` limited to same-repo branches (`github.event.pull_request.head.repo.full_name == github.repository`), "require approval for all outside collaborators", and the runner offline otherwise |
| **Local run + commit-status attestation** (built) | **recommended now** | no secrets, no infrastructure, no legal question; only users with write access can post statuses; stale attestations cannot cover new commits; trust is the developer's honesty (same as today's manual runs, now visible and enforceable) |
| Record/replay ("cassettes" of memory reads and button presses) | **no** | a replay only validates byte-identical call sequences, i.e. it fails exactly when the code under test changes — the case we want to catch |
| More decomp-derived unit tests | keep doing it | the generators already pin maps, tutors, shops, boulder floors, gates; they catch data drift, not driver bugs |
| **Build the ROM inside CI from the public decomp** | **viable, owner's call** | see below |

## Building the ROM in CI from pret/pokefirered (the only fully automatic ROM-free route)

Evidence gathered:

* The decomp's expected hash for the US LeafGreen build is `574fa542ffebb14be69902d1d36f1ec0a4afd71e` (`leafgreen.sha1`). The retail ROM this project is developed against
  (the maintainer's ROM) has **exactly that SHA-1**, so `make` with `GAME_VERSION=LEAFGREEN COMPARE=1` yields a byte-identical ROM: every address in `game/constants.py`
  (derived on that ROM) holds.
* pret's own CI does this on every push (`.github/workflows/build.yml`): checkout `pret/pokefirered` + `pret/agbcc`, `apt install binutils-arm-none-eabi libpng-dev`, build agbcc,
  `make -j all` with `COMPARE=1`. `COMPARE=1` fails the build unless the SHA-1 matches the retail ROM — i.e. a CI job could *prove* it is testing the real game.
* The ROM would exist only on the ephemeral runner: never committed, never uploaded as an artifact, never put in the Actions cache (cache the agbcc toolchain only).

Caveats, honestly:

1. **Legal comfort is the owner's decision.** pret does this publicly, but the decomp's assets are still Nintendo's; building a game ROM in your own Actions runs is the same activity at a
   different address. Nothing here should be switched on without that decision.
2. **Fixtures are the real blocker, not the ROM.** `*.ss1` states embed ROM-derived video memory, so they cannot be committed either. CI would have to *regenerate* them from a seed:
   `work.sav` (a battery save: player data, no ROM content) plus scripted staging with the harness helpers (`fly_to`, `set_badges`, `give_item`, `patch_mon`, `boost_party`…). Today's 14
   fixtures came from play-throughs and run checkpoints; a recipe-based generator needs one new primitive (`warp_to(map, x, y)` — write the warp destination and trigger the warp) and
   about a day to reproduce the 13 states `tests/live` loads. `post_hof.ss1` is already produced by a test (`test_the_credits_end_in_a_soft_reset…`) from `league_champion.ss1`.
3. **Cost.** The whole suite is long (see the measured baseline below); a per-PR run is unrealistic. A nightly or `workflow_dispatch` job on `main` is the realistic shape.
4. **libmgba on ubuntu.** The bindings need libmgba 0.10.x (0.11 does not build; see [getting started](getting-started.md#libmgba-010x)). Whether Ubuntu's `libmgba-dev` works is unverified — it needs one trial run.

Suggested phasing if the owner wants it: (1) `tools/make_live_fixtures.py` working locally from `work.sav` (started: it rebuilds three fixtures from recipes with Fly / `add_mon` / `go_to` — no `warp_to` was needed for those; dungeon-interior states still do) (useful on its own: fixes "contributors are blocked on missing
`.ss1` files"), (2) a manual `workflow_dispatch` job that builds the ROM, regenerates fixtures, builds the binding and runs a smoke subset, (3) nightly full run + status on `main`.

## The end-to-end regression (the fourth checkbox)

`evals` has `full_chain` (goal: `hall_of_fame`), but with a real model it takes days — run by hand. The model-free equivalent is the scripted chain: `agent/scripted_policy.py`'s `ChainPolicy` answers every
decision with the real skills (`quest()` for each open beat, `grind` / `heal` / `shop` when a quest says the team is not ready, the same battle logic for every fight) and no model:

    python tools/scripted_run.py --goal clear --chain --state saves/live/route23_stuck.ss1 --max-steps 6000 --max-wall 10800

It boots from a COPY of the battery save (an in-game save must never overwrite the real one), writes a normal run log under `logs/scripted/` and ends with the scorecard. A clean run ends
`reason='goal', passed=True` on the Hall of Fame map (1, 80). Reference run, 2026-11-28, from `route23_stuck`: **passed — 1,937 steps, 74 level-ups, 5 blackouts, 41 min**; v0.32.0 reproduced those step and level-up counts exactly on 2026-11-29 (48 min, two runs sharing the machine), and v0.33.0 passed too — 1,442 steps, 96 level-ups, 7 blackouts, 54 min. A run that ends
`reason='stalled'` names the beat and the last result: that is where a model would stall too. The three things it found and fixed on 2026-11-28, after the Level wall made the League un-skippable:

- its progress check counted only badges / maps / levels, so a grind toward the L46 bar (experience long before a level) tripped the 40-call stall → the party's total experience, in 1,000-point steps, counts (`read_party_exp`);
- inside the sealed League rooms `heal()` answers 'press on with quest(...)' and the policy healed again for 40 calls → that refusal now means 'go on without healing for a few decisions';
- after many League losses the advisory bar rose and `grind()` from the Plateau found no grass ('call grind() again' read as 'not ready') → a no-grass grind makes the policy ignore the advisory and call the quest again.

It takes about 45 minutes and nothing but the ROM and the fixture, so it belongs in an overnight or pre-release run rather than every PR (`tools/live_suite.py` stays the per-PR gate).

## Measured baseline — and what the first full run found

The first full run of `tools/live_suite.py` on `main` (78 tests, ~37 minutes on an M-series Mac) was **75 passed, 3 failed** — three problems no CI check could have seen:

| failure | cause | fix |
|---|---|---|
| `victory_road_quest_reaches_indigo_plateau` | **a real regression**, shipped with the Articuno PR (#302): `use_hm('surf')` started walking to elevation-3 shores first and blocked `walk_to` from starting Surf itself, which Route 23's river crossing relied on. Bisected over three runs: green at `9c4e48d`/`5859df8`, red at `65e69ce` | the old nearest-shore search is restored byte for byte; the elevation-3 shores (needed for Seafoam B4F) are a *second pass*, only when the nearest six fail |
| `tea_quest_then_the_saffron_gate_guard_lets_you_in` | stale assertions: `silph_co` has a driver now ("no script" is never said), and the one-time readiness warning answers the first `quest()` call | tolerate both |
| `quest_brock_travels_to_the_gym…` | passed alone, failed in the full run: **state leaked between tests** — one shared runtime kept skill state and long-term memory (`gyms_beaten`), so quest('brock') headed for Misty's gym | `Live.load` resets every declared `SkillState` field and `ltm.data` |

A second full run then showed two tests that only passed by luck (`test_inspect_pokemon_and_the_catch_report…` threw its 3 Poké Balls at a foe whose first throw always breaks free and mis-used `give_item`, which only fills the Items pocket); both were made deterministic.
Final state: **78/78** (31 minutes). The value of the exercise is the point of this document: the regression above was sitting on `main` with every CI check green.

Rule of thumb that falls out of it: the live suite has to run before merging anything under the guarded paths, and a *full* run, because several bugs only show up through test interaction.
