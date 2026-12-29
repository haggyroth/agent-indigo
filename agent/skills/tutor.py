"""tutor(move, pokemon?, forget?): the Kanto move tutors (knowledge/tutors.py, generated from the decomp).

Each tutor is an NPC who teaches ONE move, once, free of charge, to a party Pokémon whose tutor learnset has that move (the party screen greys the others out). The flow, from
the decomp (data/scripts/move_tutors.inc): talk → "teach it?" YES → "it can only be learned once" YES → the party screen (gPartyMenu.slotId) → [a full moveset: "delete a move?" YES
→ the summary screen picks the move to forget] → the move is learned and FLAG_TUTOR_* is set. Driven by what the screen IS (callback2 / a live Yes-No box); the loop ends the moment the
move is in the Pokémon's list — one more A would talk to the NPC again."""
import re

from game.constants import Addr
from game.state import GameContext
from knowledge.tutors import LEARNSETS, TUTORS
from knowledge.vr_data import FLOORS as VR_FLOORS

_MIMIC_DOLL = 80                              # ITEM_POKE_DOLL (the Copycat only teaches Mimic for one)


def _norm(text) -> str:
    return re.sub(r"[^a-z]", "", str(text).lower())


class TutorMixin:
    @staticmethod
    def _resolve_tutor(move: str):
        key = _norm(move)
        hits = [k for k, row in TUTORS.items() if key in (_norm(k), _norm(row[0]))]
        hits = hits or [k for k, row in TUTORS.items() if key and (key in _norm(row[0]) or key in _norm(k))]
        return hits[0] if len(hits) == 1 else None

    def _tutor_pick(self, party, row, pokemon: str):
        """(slot, error): the Pokémon to teach — the named one, else the highest-level capable one that doesn't know the move yet."""
        name, bit = row[0], 1 << row[1]
        capable = [(i, p) for i, p in enumerate(party) if LEARNSETS.get(p.species_id, 0) & bit and name not in (p.move_names or []) and p.max_hp]
        if pokemon:
            slot, err = self._pick_party(pokemon, party)
            if slot is None:
                return None, err
            if slot not in [i for i, _p in capable]:
                who = party[slot].nickname or party[slot].species_name
                knows = name in (party[slot].move_names or [])
                return None, (f"{who} already knows {name}." if knows else f"{who} can't learn {name} from the tutor.")
            return slot, ""
        if not capable:
            return None, (f"Nobody in your party can learn {name} from its tutor (or they already know it). Species that can: "
                          f"{', '.join(sorted({p.species_name for p in party if LEARNSETS.get(p.species_id, 0) & bit})) or 'none of yours'}.")
        return max(capable, key=lambda ip: ip[1].level)[0], ""

    def _walk_to_giver(self, tmap, xy, who: str, place: str, call: str) -> str:
        """Travel to the person at `xy` on map `tmap` and stand next to them. '' when there, else the message to hand back (a battle on the way, or why not)."""
        from knowledge import ferry as fy
        from knowledge.map_graph import node_for
        from knowledge.navigation import MAP_NAMES
        nx, ny = xy
        dest = MAP_NAMES.get(tuple(tmap))
        isle = fy.island_of_map(tuple(tmap))
        if isle and tuple(self.reader.read_current_map()) != tuple(tmap):
            dest = dest or f"map:{tmap[0]},{tmap[1]}"                          # the Sevii interiors have no go_to name: the map tuple is the address
            if fy.island_of_map(self.reader.read_current_map()) != isle:       # another island, or the mainland: take the Seagallop first
                out = self._ferry(str(isle))
                if not out.startswith("Sailed"):
                    return f"Can't reach {who} ({place}): {out}"
        # A split map: go to the PART they stand in. "Route 4" lands on either side of Mt. Moon, and the two tutors there are only reached out of its east exit.
        part = next((n for n in (node_for(*tmap, nx + dx, ny + dy) for dx, dy in ((0, 1), (-1, 0), (1, 0), (0, -1))) if len(n) == 3), None)
        if part:
            dest = f"map:{part[0]},{part[1]},{part[2]}"
        dest = dest or f"map:{tmap[0]},{tmap[1]}"

        def there() -> bool:
            here = tuple(self.reader.read_current_map())
            return here == tuple(tmap) and (part is None or node_for(*here, *self.reader.read_player_pos()) == part)
        spot, arrived, still = ("tutor", 0, tuple(tmap), nx, ny), False, 0
        for _ in range(12):
            # Inside Victory Road the ordinary walker cannot cross the boulder puzzles: the planner the sweep uses pushes the way to the tile beside them.
            if tuple(tmap) in VR_FLOORS and tuple(self.reader.read_current_map()) in VR_FLOORS:
                status, _target, note = self._route_victory([spot], spot, call)
                if status == "there":
                    arrived = True
                    break
                if status == "battle":
                    return self._quest_battle(call, "Victory Road")
                if status in ("no", "wait"):
                    return f"Can't reach {who} ({place}): {note}"
                continue
            if there():
                break
            before = (tuple(self.reader.read_current_map()), tuple(self.reader.read_player_pos()))
            out = self._go_to(dest, mode="yield", resume_call=call)
            if self._battle_is_on():
                return out
            if there():
                break
            # Two trips that did not move the player say the same thing again: hand the reason over instead of "call again" (a run called tutor() four times on Victory Road).
            still = still + 1 if (tuple(self.reader.read_current_map()), tuple(self.reader.read_player_pos())) == before else 0
            in_cave = tuple(tmap) in VR_FLOORS and tuple(self.reader.read_current_map()) in VR_FLOORS      # the trip got into the cave: the planner takes it from here
            if not in_cave and (still >= 2 or any(s in out for s in ("Can't get to", "No route", "Blocked", "gated", "no walking route"))):
                return f"Can't reach {who} ({place}): {out}"
        if not arrived and not there():
            return f"Didn't reach {who} ({place}) yet — call {call} again to continue."
        if not self._approach_adjacent(nx, ny):
            spot = self._clerk_spot((nx, ny))                  # behind a counter (the Counter tutor on Celadon's 3F): stand across it and face them
            if spot is not None:
                self._walk_to(*spot[0])
            if spot is None or tuple(self.reader.read_player_pos()) != spot[0]:
                return f"Couldn't walk up to {who} at ({nx},{ny}) in {place}."
            self.mgba.tap(spot[1])                             # the counter is solid: this turns, it does not step
            self.mgba.tick(16)
        return ""

    def _gift_tm(self, iid: int, pokemon: str = "", forget: str = "") -> str:
        """One of the two free TMs an NPC hands over: go there, talk, then teach it if a Pokémon was named."""
        from knowledge.move_plan import GIFT_NPCS, GIFTS
        from knowledge.tmhm import TMHM
        flag, giver, place = GIFTS[iid]
        label, move, _move_id = TMHM[iid]
        if self.reader.detect_context() == GameContext.IN_BATTLE:
            return "You're in a battle — finish it first."
        if not self.reader.read_flag(flag):
            tmap, (nx, ny) = GIFT_NPCS[iid]
            args = ", ".join([repr(move)] + ([f"pokemon={pokemon!r}"] if pokemon else []) + ([f"forget={forget!r}"] if forget else []))
            if (problem := self._walk_to_giver(tmap, (nx, ny), giver, place, f"tutor({args})")):
                return problem
            px, py = self.reader.read_player_pos()
            if (face := self._facing_dir(px, py, nx, ny)):
                self.mgba.tap(face)
            self.mgba.tap("A")
            self.mgba.tick(40)
            for _ in range(6):
                self._advance_to_control(tries=30)
                if self.reader.read_flag(flag):
                    break
            if not self.reader.read_flag(flag):
                return f"Talked to {giver} but didn't get {label} {move} — call tutor({move!r}) again."
        if iid not in dict(self.reader.read_tmhm_pocket()):
            return f"You already had {label} {move} from {giver} and it has been used."
        if not pokemon:
            return f"You have {label} {move} — teach_move({label!r}, pokemon=<name>)."
        return self._teach_move(label, pokemon, forget)

    def _tutor(self, move: str, pokemon: str = "", forget: str = "") -> str:
        from agent import events
        from knowledge.leafgreen_data import MOVE_POWER
        from knowledge.tmhm import HM_MOVE_NAMES, pick_forget
        key = self._resolve_tutor(move)
        if key is None:
            from knowledge.move_plan import gift_for
            if (iid := gift_for(move)) is not None:
                return self._gift_tm(iid, pokemon, forget)
            return f"No tutor teaches {move!r}. Tutor moves: {', '.join(row[0] for row in TUTORS.values())}."
        name, _idx, tmap, (nx, ny), flag, place, note = TUTORS[key]
        if self.reader.read_flag(flag):
            return f"The {place} tutor already taught {name} (it is a one-time lesson)."
        if self.reader.detect_context() == GameContext.IN_BATTLE:
            return "You're in a battle — finish it first."
        if key == "mimic" and not self.reader.count_item(_MIMIC_DOLL):
            return "The Copycat only teaches Mimic for a Poké Doll (buy one at the Celadon Dept. Store 2F, or find one): have it in the bag first."
        party = self.reader.read_party()
        slot, err = self._tutor_pick(party, TUTORS[key], pokemon)
        if slot is None:
            return err
        mon = party[slot]
        who = mon.nickname or mon.species_name
        before = list(mon.move_names or [])
        forget_idx = None
        if len([m for m in before if m]) >= 4:
            if forget:
                forget_idx = next((i for i, m in enumerate(before) if m and m.lower() == forget.strip().lower()), None)
                if forget_idx is None or before[forget_idx] in HM_MOVE_NAMES:
                    return f"{who} doesn't know {forget!r} or it is an HM move (moves: {', '.join(m for m in before if m)})."
            else:
                forget_idx = pick_forget(before, name, MOVE_POWER)
            if forget_idx is None:
                return (f"{who} knows four moves and none is safe to forget ({', '.join(before)}): call tutor('{name}', '{who}', forget='<move>').")
        if (problem := self._walk_to_giver(tmap, (nx, ny), f"the {name} tutor", place, f"tutor({name!r})")):
            return problem
        px, py = self.reader.read_player_pos()
        face = self._facing_dir(px, py, nx, ny)
        if face:
            self.mgba.tap(face)
        self.mgba.tap("A")
        self.mgba.tick(40)

        def learned() -> bool:
            return name in (self.reader.read_party()[slot].move_names or [])

        asked, picked, gave_up = 0, 0, False
        for _ in range(90):
            if learned():
                break
            cb2 = self.mgba.read32(Addr.GMAIN_CALLBACK2)
            if cb2 == Addr.CB2_PARTY_MENU and self._menus.choice_live():       # a Yes/No box ON the party screen ("make it forget a move to learn X?") — YES
                self._menus.answer_prompt("yes")
                self.mgba.tick(50)
            elif cb2 == Addr.CB2_PARTY_MENU:                  # "Which POKéMON?" (the incapable ones are greyed out)
                picked += 1
                if picked > 14 or not self._party_cursor_to(slot):
                    gave_up = True
                    break
                self.mgba.tap("A")
                self.mgba.tick(60)
            elif cb2 == Addr.SUMMARY_CB2:                     # "forget which move?" — the same screen teach_move drives: settle, then walk the cursor (live-verified there)
                self.mgba.tick(60)
                idx = forget_idx if forget_idx is not None else 0
                for _ in range(12):
                    cur = self.mgba.read8(Addr.SUMMARY_MOVE_CURSOR)
                    if cur == idx:
                        break
                    self.mgba.tap("Down" if cur < idx else "Up")
                    self.mgba.tick(16)
                if forget_idx is None or self.mgba.read8(Addr.SUMMARY_MOVE_CURSOR) != idx:
                    gave_up = True
                    break
                self.mgba.tap("A")
                self.mgba.tick(70)
            elif cb2 != Addr.CB2_OVERWORLD:                   # a screen loading: inputs there act on whatever is highlighted — wait
                self.mgba.tick(20)
            elif self._menus.choice_live():                   # "teach it?" / "only once, OK?" / "delete a move?" — YES each time
                self._menus.answer_prompt("yes")
                asked += 1
                self.mgba.tick(50)
            else:
                self.mgba.tap("A")
                self.mgba.tick(40)
        for _ in range(12):                                   # the learning text ("1, 2 and... Poof!") finishes after the last press
            if learned():
                break
            self.mgba.tick(30)
        done = learned()
        free = 0
        for _ in range(30):                                   # the tutor's closing lines: B, never A (that talks to him again), until the field is really back
            if self.reader.detect_context() == GameContext.OVERWORLD:
                free += 1
                if free == 2:
                    break
                self.mgba.tick(15)
                continue
            free = 0
            self.mgba.tap("B")
            self.mgba.tick(30)
        if done:
            events.emit("note", f"{who} learned {name} from the tutor", log=False)
            lost = [m for m in before if m and m not in (self.reader.read_party()[slot].move_names or [])]
            return f"{who} learned {name} from the {place} tutor" + (f", forgetting {lost[0]}." if lost else ".")
        self._menus.close_menus()
        return (f"The {place} tutor didn't teach {name} to {who}" + (" (the menu cursor wouldn't move or no move was safe to forget)" if gave_up else "")
                + f". Talk to the tutor at ({nx},{ny}) and answer YES, then pick {who}.")
