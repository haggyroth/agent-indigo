# Agent Indigo documentation

| | |
|---|---|
| [Getting started](getting-started.md) | Requirements, install, configure, run, troubleshoot |
| [Architecture](architecture.md) | The decision loop, observation, skills, the knowledge layer, module boundaries |
| [Configuration](configuration.md) | Every environment variable |
| [Tools](tools.md) | The generated tool table |
| [Models](models.md) | Choosing a model, context sizing, spend controls |
| [Memory, journals and logs](memory-and-logs.md) | Long-term memory, per-save journals, checkpoints, run logs |
| [Testing](testing.md) | Unit tests, the live suite, the eval harness |
| [Performance metrics](performance-metrics.md) | Scoring and comparing whole playthroughs ([first report](reports/hall-of-fame-2026-12.md), [beam run](reports/hall-of-fame-beam-2027-01.md), [generated comparison](reports/hall-of-fame-comparison.md)) |
| [Live CI](live-ci.md) | Why the live suite is attested locally, and how |

**Design records** (dated; the code is what counts now)

| | |
|---|---|
| [Run modes](run-modes-design.md) | The design behind completionist and Nuzlocke runs |
| [Fly in the Sevii Islands](plan-sevii-flight.md) | Investigated, not implemented |

**Reference**

| | |
|---|---|
| [Gen III data structures](reference/gen3-data.md) | Party structs, XOR decryption, dialog observation |
| [Game knowledge](reference/game-knowledge.md) | LeafGreen strategy and facts the prompts are built from |
| [RAM map](reference/ram-map.md) | Community Pokémon FireRed/LeafGreen RAM offsets (third-party, credited) |
| [Archive: mGBA-http](archive/mgba-http.md) | The retired HTTP backend — historical only |

Also: [CLAUDE.md](../CLAUDE.md) (operational reference for AI coding assistants), [CONTRIBUTING](../CONTRIBUTING.md), [CHANGELOG](../CHANGELOG.md).
