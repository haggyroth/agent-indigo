# Plan: Fly in the Sevii Islands

Status: investigated 2026-12-16, not implemented.

## Summary

Fly works on the islands, but only **within one region map**. There are three:

| Group | Islands you can fly between | From any outdoor map of |
|---|---|---|
| A | One, Two, Three | One–Three Island and their routes |
| B | Four, Five | Four–Five Island and their routes |
| C | Six, Seven | Six–Seven Island and their routes |

Crossing groups, or going to or from Kanto, still needs the Seagallop. The region map has a "switch map" button, but the game
turns it off for the Fly map (`sRegionMapPermissions[REGIONMAP_TYPE_FLY].HAS_SWITCH_BUTTON = FALSE` in pokefirered
`src/region_map.c`), so there is no menu trick around this.

## What the agent does today

- `fly_to` refuses on every Sevii map before pressing anything ("Fly can't cross the sea…", `agent/skills/hm.py`, the `side_of(here)` check).
- `FLY_SPOTS` (`knowledge/fly_spots.py`) holds the 11 Kanto destinations only.
- `_fly_ahead` (`agent/skills/nav.py`), which makes `go_to` fly by itself when that beats walking, returns early on any Sevii map.

So on the islands every trip is on foot plus ferry, including "I'm at the far end of a route and want the Pokémon Center".

## Verified on the ROM

From a copy of a real run's checkpoint (Five Island, Fly on the team), driving the Fly map with the same cursor code `_fly_to`
already uses. Four's and Six's visited flags were staged on for the test.

| Flight | Result |
|---|---|
| Five → Four | landed on (3, 15) at (18, 21) |
| Four → Five | landed on (3, 16) at (18, 7) |
| One → Three | landed on (3, 14) at (14, 28) |
| Three → Two | landed on (3, 13) at (21, 8) |
| Seven → Six | landed on (3, 18) at (11, 12) |
| Six → Seven | landed on (3, 17) at (12, 4) |

No new RAM addresses or menu handling were needed.

## The data

| Town | Group | Map | Fly-map cursor cell | Landing tile | Visited flag |
|---|---|---|---|---|---|
| One Island | A | (3, 12) | (1, 8) * | (14, 6) * | `0x89B` |
| Two Island | A | (3, 13) | (9, 9) | (21, 8) | `0x89C` |
| Three Island | A | (3, 14) | (18, 12) | (14, 28) | `0x89D` |
| Four Island | B | (3, 15) | (3, 4) | (18, 21) | `0x89E` |
| Five Island | B | (3, 16) | (16, 11) | (18, 7) | `0x89F` |
| Six Island | C | (3, 18) | (17, 5) | (11, 12) | `0x8A1` |
| Seven Island | C | (3, 17) | (5, 8) | (12, 4) | `0x8A0` |

\* From the decomp (layout header and `heal_locations.json`); One Island was flown *from* but not *to*. Phase 1's live test covers it.
Note that Six and Seven are swapped relative to their numbers, both in map id and in flag order.

## Implementation

### Phase 1: `fly_to` works within a group (small)

1. Add the seven towns to `knowledge/fly_spots.py` with a group on each entry (Kanto is its own group), plus their landing tiles.
2. In `_fly_to`, replace the `side_of(here)` refusal with a group comparison. On a mismatch, say which islands are reachable by air
   from here and that `go_to(<town>)` takes the ferry for the rest. Still refuse before pressing anything.
3. Tighten the name match: it is a substring match today, so once there are eight "… island" keys, `fly_to("island")` would
   silently pick one. Require a unique match.
4. Update the `fly_to` tool description, then run `python tools/gen_tool_docs.py`.

Tests: unit tests for group matching and ambiguous names; one live test per group, including a flight **to** One Island.

### Phase 2: `go_to` flies by itself on the islands (medium)

1. `_fly_towns` returns only towns in the current map's group.
2. Drop the `side_of(cur)` early return in `_fly_ahead_inner`, and run it when the target is in the same group.
3. Order matters for same-group, different-island trips (Five → Four): there is no walking route, so today `go_to` goes to the
   harbor and sails. Try the flight before the ferry step.

Tests: live `go_to("Four Island")` from Five Island makes no ferry trip; `go_to` from the far end of a long route (Kindle Road,
Water Path) to its town flies; a Kanto trip is unchanged.

### Phase 3: fly the first or last leg of a ferry trip (optional)

For trips across groups, the expensive part is often the walk to the harbor. Fly to the current island's town first, sail, then
fly from the arrival island to the target town when that is in the arrival group. Measure after phase 2 before building this; it
may not pay for the extra branching.

## Things that could bite

- `memory/journals.py` derives visited towns by iterating `FLY_SPOTS`, and one live test iterates `FLY_SPOTS.values()`. Both need
  checking when Sevii entries appear in the table.
- `_fly_to` confirms arrival by map id, which is fine here, but `_fly_failed` is keyed by map; a refused cross-group flight must not
  mark a map as un-flyable.
- The islands use map group 3 for outdoor maps like Kanto does, so the existing outdoors check holds. Caves (group 1) stay refused.
