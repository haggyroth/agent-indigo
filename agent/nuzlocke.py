"""A live Nuzlocke run: the rules (knowledge.nuzlocke) against the game, remembered in the ledger (memory.nuzlocke_ledger). The skills ask it before they catch, fight, heal or switch.

State is POLLED, not caught as it happens: `tick()` reads what is true now (fainted Pokémon, Poké Balls owned) and latches it. A fainted Pokémon stays at 0 HP until something heals it, so
polling on every tick, after every tool, at the end of every battle and before every heal misses nothing — and once recorded, a death holds whatever the HP later says."""
from __future__ import annotations

from agent.skills.base import log_once
from game.constants import Addr
from game.state import GameContext, true_species, wiped_out
from knowledge import nuzlocke as rules
from knowledge.gates import SILPH_SCOPE
from knowledge.one_shot import is_one_shot
from knowledge.run_modes import NuzlockeOptions
from memory.nuzlocke_ledger import NuzlockeLedger

BATTLE_TYPE_ROAMER = 1 << 10
# Battles that are not an encounter of this run's: trainers, link, the old man's and the Poké Dude's demonstrations.
NOT_WILD = Addr.BATTLE_TYPE_TRAINER | (1 << 1) | (1 << 9) | (1 << 16)


class NuzlockeRun:
    def __init__(self, reader, ledger: NuzlockeLedger, options: NuzlockeOptions):
        self.reader, self.ledger, self.options = reader, ledger, options

    # ── polling ──
    @property
    def over(self) -> str:
        return self.ledger.over

    def tick(self) -> list[str]:
        """Latch what is true now. Returns a line for each thing that is new (a death, the rules starting, the end)."""
        try:
            return self._tick()
        except Exception:
            log_once("nuzlocke.tick", "nuzlocke.tick: a read failed (will poll again)")
            return []

    def _tick(self) -> list[str]:
        news = []
        party = self.reader.read_party()
        if not self.ledger.started:
            bag = self.reader.read_bag()
            if not any(bag.get(b, 0) for b in rules.BALL_ITEMS):
                return news
            self.ledger.start()
            news.append("NUZLOCKE rules are now in force: you have Poké Balls.")
        self.encounter()                          # a wild battle met inside a tool is recorded before the model can flee it
        area = self._area()
        for mon in party:
            if mon.valid and not mon.is_egg and mon.personality and mon.max_hp and mon.current_hp == 0:
                name = mon.nickname or mon.species_name
                if self.ledger.record_death(mon.personality, name, mon.species_name, mon.level, area):
                    news.append(f"☠ {name} ({mon.species_name} L{mon.level}) DIED in {area}.")
        if wiped_out(party):
            news += self.end("blackout — every Pokémon in the party fainted")
        return news

    def end(self, why: str) -> list[str]:
        if not self.ledger.started or self.ledger.over:
            return []
        self.ledger.end(why)
        return [f"NUZLOCKE OVER: {why}."]

    def _area(self) -> str:
        return rules.area_of(self.reader.read_current_map())

    # ── the dead ──
    def is_dead(self, mon) -> bool:
        return self.ledger.is_dead(mon.personality)

    def is_dead_pid(self, pid: int) -> bool:
        """For a boxed Pokémon, which the reader gives as a dict."""
        return self.ledger.is_dead(pid)

    def dead_in(self, party) -> list:
        return [p for p in party if self.is_dead(p)]

    # ── encounters and catching ──
    def encounter(self) -> rules.Call | None:
        """The rules' call on the wild Pokémon in front of the player, recording the area's encounter the first time it is met. None when there is no wild encounter to judge."""
        if not self.ledger.started or self.reader.detect_context() != GameContext.IN_BATTLE:
            return None
        flags = self.reader.client.read32(Addr.BATTLE_TYPE_FLAGS)
        if flags & NOT_WILD or (flags & Addr.BATTLE_TYPE_GHOST and not self._can_see_ghosts()):
            return None
        foe = self.reader.read_enemy_lead()
        if not foe or not foe.species_id or not foe.max_hp:
            return None
        map_key = tuple(self.reader.read_current_map())
        area = rules.area_of(map_key)
        species, name = true_species(foe)                      # a transformed Ditto is judged, and recorded, as a Ditto
        static = bool(flags & BATTLE_TYPE_ROAMER) or is_one_shot(species, map_key)
        owned = {rules.family(s) for s in self.reader.read_dex_owned_ids()}
        call = rules.judge(area, foe.personality, species, self.ledger.encounter(area), owned, bool(foe.is_shiny), static, self.options)
        if call.claims:
            self.ledger.record_encounter(area, foe.personality, name, foe.level)
        return call

    def protected_encounter(self) -> bool:
        """Is the wild Pokémon here one the player may catch? Then no code fights or flees it: that choice is the model's."""
        try:
            call = self.encounter()
        except Exception:
            log_once("nuzlocke.protected", "nuzlocke: could not judge the encounter — handing it to the model")
            return True
        return bool(call and call.catch)

    def refuse_catch(self) -> str:
        """Why no ball may be thrown here ('' = allowed). Unreadable counts as not allowed: a wrong catch cannot be taken back."""
        if not self.ledger.started:
            return ""
        try:
            call = self.encounter()
        except Exception:
            log_once("nuzlocke.refuse_catch", "nuzlocke: could not judge the encounter for a catch")
            call = None
        if call is None:
            return "NUZLOCKE: couldn't tell which encounter this is — wait_frames(30) and try again."
        return "" if call.catch else f"NUZLOCKE: {call.reason}. No ball was thrown."

    def caught(self) -> None:
        """A ball just held: mark the area's encounter caught."""
        try:
            foe = self.reader.read_enemy_lead()
            if foe:
                self.ledger.mark_caught(self._area(), foe.personality)
        except Exception:
            log_once("nuzlocke.caught", "nuzlocke: could not mark the catch (the area's encounter is recorded already)")

    def _can_see_ghosts(self) -> bool:
        """With the Silph Scope a ghost is an ordinary wild Pokémon; without it, it is nobody's encounter."""
        return SILPH_SCOPE in self.reader.read_key_items()

    # ── levels and items ──
    def over_cap(self, party) -> tuple[int, list]:
        """(the cap, living party members above it); (0, []) when the level cap is off."""
        if not self.options.level_cap:
            return 0, []
        cap = rules.level_cap(self.reader.read_badges()[1])
        return cap, [p for p in party if p.current_hp > 0 and p.level > cap]

    def refuse_item(self, item_id: int, in_battle: bool) -> str:
        if not self.ledger.started:
            return ""
        if item_id in rules.REVIVE_ITEMS:
            return "NUZLOCKE: no Revives — a fainted Pokémon is dead."
        if in_battle and not self.options.battle_items and item_id not in rules.BALL_ITEMS:
            return "NUZLOCKE: no Bag items in battle (Poké Balls aside)."
        return ""

    # ── what the model sees ──
    def line(self, party, in_battle: bool) -> str:
        """The observation's NUZLOCKE line."""
        if self.ledger.over:
            return f"NUZLOCKE OVER: {self.ledger.over}."
        if not self.ledger.started:
            return "NUZLOCKE: the rules start once you have Poké Balls."
        bits = []
        if in_battle:
            call = self.encounter()
            if call:
                bits.append(("✔ " if call.catch else "✘ ") + call.reason)
        else:
            area = self._area()
            rec = self.ledger.encounter(area)
            bits.append(f"{area}: encounter " + (f"used ({rec['species']} L{rec['level']}, {'caught' if rec['caught'] else 'not caught'})" if rec else "still open"))
        dead = self.dead_in(party)
        if dead:
            bits.append("DEAD in your party: " + ", ".join(p.nickname or p.species_name for p in dead) + " — heal() buries them in the PC")
        cap, over = self.over_cap(party)
        if over:
            bits.append(f"level cap L{cap}: " + ", ".join(f"{p.nickname or p.species_name} L{p.level}" for p in over) + " may not fight the next Leader")
        elif cap:
            bits.append(f"level cap L{cap}")
        bits.append(f"deaths so far: {len(self.ledger.deaths)}")
        return "NUZLOCKE: " + " · ".join(bits)
