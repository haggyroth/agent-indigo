# Game knowledge

Strategy and facts about Pokémon LeafGreen that the agent's prompts and knowledge modules are built from. Most of the runtime data under `knowledge/` is now *generated* from the pokefirered decompilation (`tools/gen_*.py`); this is the human-readable background.

## Overview

### Type Chart (Gen III — no Fairy)

Row = attacking type. `2`=super effective, `½`=not very, `0`=immune.

|   | NOR | FIR | WAT | ELE | GRS | ICE | FIG | POI | GRD | FLY | PSY | BUG | ROC | GHO | DRG | DRK | STL |
|---|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|:---:|
|NOR| 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 |½| **0** | 1 | 1 |½|
|FIR| 1 |½|½| 1 | **2** | **2** | 1 | 1 | 1 | 1 | 1 | **2** |½| 1 |½| 1 | **2** |
|WAT| 1 | **2** |½| 1 |½| 1 | 1 | 1 | **2** | 1 | 1 | 1 | **2** | 1 |½| 1 | 1 |
|ELE| 1 | 1 | **2** |½|½| 1 | 1 | 1 | **0** | **2** | 1 | 1 | 1 | 1 |½| 1 | 1 |
|GRS| 1 |½| **2** | 1 |½| 1 | 1 |½| **2** |½| 1 |½| **2** | 1 |½| 1 |½|
|ICE| 1 |½|½| 1 | **2** |½| 1 | 1 | **2** | **2** | 1 | 1 | 1 | 1 | **2** | 1 |½|
|FIG| **2** | 1 | 1 | 1 | 1 | **2** | 1 |½| 1 |½|½|½| **2** | **0** | 1 | **2** | **2** |
|POI| 1 | 1 | 1 | 1 | **2** | 1 | 1 |½|½| 1 | 1 | 1 |½|½| 1 | 1 | **0** |
|GRD| 1 | **2** | 1 | **2** |½| 1 | 1 | **2** | 1 | **0** | 1 |½| **2** | 1 | 1 | 1 | **2** |
|FLY| 1 | 1 | 1 |½| **2** | 1 | **2** | 1 | 1 | 1 | 1 | **2** |½| 1 | 1 | 1 |½|
|PSY| 1 | 1 | 1 | 1 | 1 | 1 | **2** | **2** | 1 | 1 |½| 1 | 1 | 1 | 1 | **0** |½|
|BUG| 1 |½| 1 | 1 | **2** | 1 |½|½| 1 |½| **2** | 1 | 1 |½| 1 | **2** |½|
|ROC| 1 | **2** | 1 | 1 | 1 | **2** |½| 1 |½| **2** | 1 | **2** | 1 | 1 | 1 | 1 |½|
|GHO| **0** | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | **2** | 1 | 1 | **2** | 1 |½|½|
|DRG| 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | 1 | **2** | 1 |½|
|DRK| 1 | 1 | 1 | 1 | 1 | 1 |½| 1 | 1 | 1 | **2** | 1 | 1 | **2** | 1 |½|½|
|STL| 1 |½|½|½| 1 | **2** | 1 | 1 | 1 | 1 | 1 | 1 | **2** | 1 | 1 | 1 |½|

**Immunities (attacker → defender does nothing):** Normal and Fighting → Ghost; Ghost → Normal; Electric → Ground; Ground → Flying (and the Levitate ability, which Gengar has); Poison → Steel; Psychic → Dark. The table in code is [`knowledge/type_chart.py`](../../knowledge/type_chart.py).

### Gen III Physical/Special Split — Critical Rule

Damage category is determined by **move type**, not per-move. This is the biggest mechanical difference from Gen IV+.

| Physical (uses Atk vs Def) | Special (uses SpAtk vs SpDef) |
|---------------------------|-------------------------------|
| Normal, Fighting, Flying, Poison, Ground, Rock, Bug, **Ghost**, **Steel** | Fire, Water, Grass, Electric, Ice, Psychic, **Dragon**, **Dark** |

**Critical consequences:**
- **Shadow Ball** (Ghost) → Physical here (it is Special from Gen IV on): it uses Attack, so it does little from a special attacker such as Alakazam.
- **Crunch/Bite** (Dark) → Special. Does NOT benefit from high Attack.
- **Aerial Ace** (Flying) → Physical. Strong on high-Attack flyers.
- **Sabrina's Alakazam** hits with SpAtk and has little Defense — bring high SpDef, and hit it physically.
- **Bug, Ghost and Dark are all 2× against Psychic.** Ghost and Bug moves use Attack; Dark moves use SpAtk. Psychic moves do nothing to Dark.

### Starter Recommendation

Bulbasaur is the easiest start: it handles the first two gyms (Vine Whip is 2× against Brock's Rock and Misty's Water) and learns Sleep Powder for catching. Charmander has the hardest early game. In a run the model picks its own starter unless `STARTER` is set.

### Gym Order and Strategy

| # | Leader | City | Type | Key Threats | Counter |
|---|--------|------|------|-------------|---------|
| 1 | **Brock** | Pewter | Rock | Geodude L12, Onix L14 | Grass/Water. Vine Whip wins. |
| 2 | **Misty** | Cerulean | Water | Starmie L21 (has Recover) | Grass/Electric. Hit fast — Recover stalls. |
| 3 | **Lt. Surge** | Vermilion | Electric | Raichu L24 | Ground. Diglett from Diglett's Cave trivializes. |
| 4 | **Erika** | Celadon | Grass | Vileplume L29 (Sleep Powder) | Fire/Ice/Flying/Poison. Lum Berry blocks sleep. |
| 5 | **Koga** | Fuchsia | Poison | Weezing L43 (Self-Destruct) | Ground/Psychic. Bring Antidotes + Full Heals. |
| 6 | **Sabrina** | Saffron | Psychic | Alakazam L43 | Bug, Ghost or Dark (2×). |
| 7 | **Blaine** | Cinnabar | Fire | Arcanine L47 | Water. Any Surf user. Requires Surf to reach. |
| 8 | **Giovanni** | Viridian | Ground | Rhydon L50 | Water/Grass/Ice. Ice Beam for Rhydon. |

### HM Requirements

| HM | Required For | Where |
|----|-------------|-------|
| **Surf (HM03)** | All water routes — required for Gym 7 | Safari Zone, the Secret House |
| **Strength (HM04)** | Boulders in caves — required for Victory Road | Fuchsia: return the Warden's Gold Teeth, found in the Safari Zone |
| Cut (HM01) | Optional tree shortcuts | S.S. Anne, Vermilion |
| Fly (HM02) | Fast travel | Route 16 house (need Cut) |
| Flash (HM05) | Rock Tunnel navigation | Route 2 Oak's aide |

### Story Path

```
Pallet → Viridian → Pewter [GYM1] → Cerulean [GYM2]
  → Vermilion: S.S. Anne (Cut HM), then [GYM3]
  → Lavender (via Rock Tunnel) → Celadon [GYM4] + Rocket Hideout (Silph Scope) + the Tea
  → Lavender: Pokémon Tower (Poké Flute) → wake Snorlax
  → Fuchsia [GYM5] + Safari Zone (Surf) + the Warden (Strength)
  → Saffron: Silph Co., then [GYM6]
  → Cinnabar Island: Pokémon Mansion (Secret Key), then [GYM7] (requires Surf)
  → Viridian [GYM8] → Victory Road → Indigo Plateau [Elite Four + Champion Gary]
```

**Critical blockers:** Rock Tunnel is dark without Flash. Pokémon Tower needs Silph Scope (Celadon Rocket Hideout). Snorlax blocks Routes 12/16 — need Poke Flute from Mr. Fuji (Lavender). Saffron's gate guards want the Tea, and Silph Co. must be cleared to unlock Sabrina. The quest beats and their order are in [`knowledge/story_beats.py`](../../knowledge/story_beats.py).

### Key Items and TMs

| Item | Location | Priority |
|------|----------|----------|
| TM26 Earthquake | Silph Co. | Critical — Ground/Physical 100 power |
| TM13 Ice Beam | Celadon Game Corner (4000 coins) | Critical — covers Dragon/Ground/Flying |
| TM24 Thunderbolt | Celadon Game Corner (4000 coins) | High |
| TM35 Flamethrower | Celadon Game Corner (4000 coins) | High |
| TM29 Psychic | Saffron man in house | High |
| Lapras | Silph Co. (free, L25) | Very High — only one available |
| Silph Scope | Celadon Rocket Hideout B4F | Critical — required for Pokémon Tower |
| Poke Flute | Mr. Fuji, Lavender | Critical — wakes Snorlax |

### Elite Four

| Trainer | Biggest Threat | Counter |
|---------|---------------|---------|
| Lorelei | Lapras L54 | Electric, Fighting, Rock |
| Bruno | Machamp L56 | Psychic, Flying |
| Agatha | Gengar L58 | Psychic, Dark (Gengar's Levitate makes Ground miss) |
| Lance | Dragonite L60 | **Ice is critical** (4× on Dragonite); Electric for Gyarados. |
| Champion | his starter, L63 | Water or Grass for Rhydon; physical moves for Alakazam; a type answer for his starter |

Levels are for the first run through the League; every team is in [`knowledge/gym_teams.py`](../../knowledge/gym_teams.py), generated from the decompilation.

---
