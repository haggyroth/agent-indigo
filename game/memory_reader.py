import logging

from typing import TYPE_CHECKING
from game.state import GameState, PokemonStatus, StateDiff, GameContext
from game.constants import Addr, SPECIES_NAMES, MOVE_NAMES, GEN3_CHARSET

logger = logging.getLogger(__name__)

# ── Gen III XOR Decryption (Tier 2) ─────────────────────────────────────────

SUBSTRUCT_ORDER = [
    "GAEM", "GAME", "GEAM", "GEMA", "GMAE", "GMEA",
    "AGEM", "AGME", "AEGM", "AEMG", "AMGE", "AMEG",
    "EGAM", "EGMA", "EAGM", "EAMG", "EMGA", "EMAG",
    "MGAE", "MGEA", "MAGE", "MAEG", "MEGA", "MEAG",
]


if TYPE_CHECKING:
    from game.mgba_core import NativeMGBAClient


def decrypt_substructs(raw_100: bytes) -> dict[str, bytes]:
    pid   = int.from_bytes(raw_100[0:4], "little")
    ot_id = int.from_bytes(raw_100[4:8], "little")
    key   = pid ^ ot_id
    enc   = bytearray(raw_100[32:80])
    for i in range(0, 48, 4):
        word = int.from_bytes(enc[i:i+4], "little") ^ key
        enc[i:i+4] = word.to_bytes(4, "little")
    order = SUBSTRUCT_ORDER[pid % 24]
    return {letter: bytes(enc[i * 12:(i + 1) * 12]) for i, letter in enumerate(order)}


def checksum_ok(raw_100: bytes) -> bool:
    """The game's own integrity check on a party/box struct: the u16 at +0x1C must equal the sum of the 24 little-endian u16 words of the DECRYPTED 48-byte
    data block (pokefirered CalculateBoxMonChecksum). Written by the game on every change, so a mismatch means we read the struct mid-write (the
    battle-load frame) — the game itself turns such a mon into a Bad Egg."""
    if len(raw_100) < 80:
        return False
    sub = decrypt_substructs(bytes(raw_100) + bytes(max(0, 100 - len(raw_100))))
    data = b"".join(sub[letter] for letter in "GAEM")        # order does not matter for a sum of words
    total = sum(int.from_bytes(data[i:i + 2], "little") for i in range(0, 48, 2)) & 0xFFFF
    return total == int.from_bytes(raw_100[0x1C:0x1E], "little")


def settled(raw: bytes) -> bytes | None:
    """`raw` with its data block encrypted as it is at rest, when the read caught the game half-way through using it; None when no such state explains the bytes.

    GetMonData / SetMonData decrypt the 12 words IN PLACE, use them, and encrypt them again (pokefirered DecryptBoxMon / EncryptBoxMon), so about one battle frame in a thousand holds a plain or
    half-converted block. Decrypting that once more gives nonsense: a wild Nidoran♀ was announced as "#371". The struct's own checksum tells which words were already plain."""
    if len(raw) < 80:
        return None
    pid, ot = int.from_bytes(raw[0:4], "little"), int.from_bytes(raw[4:8], "little")
    want = int.from_bytes(raw[0x1C:0x1E], "little")
    seen = [int.from_bytes(raw[i:i + 4], "little") for i in range(32, 80, 4)]
    plain = [w ^ pid ^ ot for w in seen]                     # what each word says if it is still encrypted; `seen` is what it says if it is already plain
    tries = [seen]                                           # the whole block plain: by far the most common
    for k in range(12):
        for mid in (plain[k], seen[k], seen[k] ^ pid, seen[k] ^ ot):        # the word the loop was on: untouched, done, or one of its two XORs done
            tries.append(seen[:k] + [mid] + plain[k + 1:])   # decrypting: the first k words are plain
            tries.append(plain[:k] + [mid] + seen[k + 1:])   # encrypting again: the first k words are encrypted
    for data in tries:
        if sum((w & 0xFFFF) + (w >> 16) for w in data) & 0xFFFF == want:
            fixed = bytes(raw[:32]) + b"".join((w ^ pid ^ ot).to_bytes(4, "little") for w in data) + bytes(raw[80:])
            sub = decrypt_substructs(fixed)
            if 1 <= parse_species(sub) <= 411 and all(m <= 354 for m in parse_moves(sub)[0]):
                return fixed
    return None


def parse_species(sub: dict) -> int:
    return int.from_bytes(sub["G"][0:2], "little")


def parse_evs(sub: dict) -> tuple:
    """(HP, Atk, Def, Spe, SpA, SpD) effort values from the E substructure (pokefirered PokemonSubstruct2)."""
    return tuple(sub["E"][0:6])


def parse_ivs(sub: dict) -> tuple[tuple, int]:
    """((HP, Atk, Def, Spe, SpA, SpD) individual values, ability slot) from the M substructure: a u32 at +4 packed as
    hp:5 atk:5 def:5 spe:5 spa:5 spd:5 isEgg:1 abilityNum:1 (pokefirered PokemonSubstruct3)."""
    v = int.from_bytes(sub["M"][4:8], "little")
    return tuple((v >> (5 * i)) & 31 for i in range(6)), (v >> 31) & 1


def parse_moves(sub: dict) -> tuple[list[int], list[int]]:
    a = sub["A"]
    return [int.from_bytes(a[i*2:(i+1)*2], "little") for i in range(4)], [a[8+i] for i in range(4)]


def decode_status(word: int) -> str:
    if word == 0: return "healthy"
    sleep = word & 0b111
    if sleep: return f"asleep ({sleep} turns)"
    if word & (1 << 3): return "poisoned"
    if word & (1 << 4): return "burned"
    if word & (1 << 5): return "frozen"
    if word & (1 << 6): return "paralyzed"
    if word & (1 << 7): return "badly_poisoned"
    return "unknown"


# ── Main reader class ────────────────────────────────────────────────────────

def active_task_funcs(client) -> set[int]:
    """The function pointers of every active gTasks entry (func u32 at +0, isActive u8 at +4)."""
    raw = client.read_range(Addr.TASKS_BASE, Addr.TASK_COUNT * Addr.TASK_STRIDE)
    return {int.from_bytes(raw[i * Addr.TASK_STRIDE:i * Addr.TASK_STRIDE + 4], "little")
            for i in range(Addr.TASK_COUNT) if raw[i * Addr.TASK_STRIDE + 4]}


def active_slot(reader, party) -> int | None:
    """Index in `party` of the Pokémon on the field, or None. By species; between two of the same species the battler's personality value decides (the first one used to be
    taken, so the twin on the bench read as fighting and the one fighting could be "switched in")."""
    species = reader.read_active_battle_species()
    hits = [i for i, p in enumerate(party) if species and p.species_id == species]
    if len(hits) > 1:
        pid = reader.read_active_battle_personality()
        hits = [i for i in hits if party[i].personality == pid] or hits
    return hits[0] if hits else None


def sides(reader) -> tuple[int, int]:
    """(our battler, the foe's battler) that the battle is about right now, as gBattleMons indexes: (0, 1) in every single battle; in a double battle ours is the one
    choosing (0 or 2) and the foe's the one an attack goes for (1 while it stands, then 3)."""
    ours, foe = getattr(reader, "our_battler", None), getattr(reader, "foe_battler", None)
    return (ours() if ours else 0), (foe() if foe else 1)


class LeafGreenReader:
    _acting = 0                    # a double battle: which of our two battlers chose last (see our_battler)

    def __init__(self, client: "NativeMGBAClient", decrypt: bool = True):
        self.client  = client
        self.decrypt = decrypt
        # Last-known-good values for the pointer-deref reads. On a title screen,
        # reset, or mid-transition frame the deref'd SaveBlock1/map pointer can be
        # 0 or stale; returning the previous good value avoids feeding garbage
        # (bad positions, or a badge flicker that the badge-increase logic would
        # misread as newly-earned) into the diff/stuck machinery (#66/#58).
        self._last_badges: tuple[int, int] = (0, 0)
        self._last_pos:    tuple[int, int] = (0, 0)
        self._last_map:    tuple[int, int] = (0, 0)
        self._epoch_extra: int = 0
        self._last_good_party: list | None = None
        # While the SaveBlock pointers are invalid (title screen, reset, a map transition frame) the SaveBlock readers return what they last read (self._cache,
        # #376) instead of a plausible-looking 0 / False / {} — "unreadable" must not look like "I have none".

    @staticmethod
    def _valid_ewram_ptr(ptr: int) -> bool:
        """True if `ptr` points into EWRAM, where SaveBlock1 / the DMA map block
        live. The pointer at 0x03005008 reads 0 or garbage on non-gameplay frames."""
        return 0x02000000 <= ptr < 0x02040000

    @property
    def _cache(self) -> dict:
        """Last good value of every SaveBlock-dependent read (a property so a reader built without __init__, as several tests do, still works)."""
        return self.__dict__.setdefault("_cache_store", {})

    @property
    def map_epoch(self) -> int:
        """How many times the game has (re)loaded a map: a floor that was left and entered again has been reloaded (its boulders reset). Taken from the emulator's own
        count of warp-loads when it keeps one (independent of how often anyone polls the map, #391); otherwise from the map changes read_current_map has SEEN."""
        return getattr(self, "_epoch_extra", 0) + getattr(self.client, "map_loads", 0)

    @map_epoch.setter
    def map_epoch(self, value: int) -> None:
        self._epoch_extra = value - getattr(self.client, "map_loads", 0)

    def reset_caches(self) -> None:
        """Forget every last-good value. Call after anything that replaces RAM wholesale (load_state, a checkpoint resume, a reset): a cached value
        from the OLD timeline must never answer for the new one. Also counts as a map change (a loaded state is a reloaded floor)."""
        self._last_badges, self._last_pos, self._last_map = (0, 0), (0, 0), (0, 0)
        self._last_good_party = None
        self.__dict__.pop("_slot_good", None)               # the per-slot fallback of read_party: a slot unreadable just after the load showed the old timeline's Pokémon
        self.__dict__.pop("_cache_store", None)
        self.map_epoch += 1

    def read_badges(self) -> tuple[int, int]:
        """Returns (badge_count, raw_bitmask).
        badge_count = popcount of the u8 bitmask (0–8).
        raw_bitmask = the u8 itself — use for bitwise diff to detect which bit flipped.

        Read via the live SaveBlock1 pointer: the block is DMA-relocated on map
        transitions, so a fixed address drifts off the badge byte after a warp and
        returns garbage (phantom badges / false milestones). If the pointer itself
        is invalid (title/reset/transition), return the last good read rather than
        a spurious 0 that would flicker and misfire the badge-increase milestone."""
        ptr = self.client.read32(Addr.SAVEBLOCK1_PTR)
        if not self._valid_ewram_ptr(ptr):
            return self._last_badges
        raw = self.client.read8(ptr + Addr.BADGES_OFFSET)
        self._last_badges = (bin(raw).count("1"), raw)
        return self._last_badges

    def detect_context(self) -> GameContext:
        # gMain.callback2 is the game's live "current screen" dispatcher and the
        # authoritative gate (verified live via libmgba). The old OVERWORLD_FLAG /
        # BATTLE_FLAGS addresses were wrong: OVERWORLD_FLAG reads 0 during
        # free-roam (inverted), and BATTLE_FLAGS is transient/persists. See the
        # constants.py notes for the full signal table.
        cb2 = self.client.read32(Addr.GMAIN_CALLBACK2)
        if cb2 == Addr.CB2_BATTLE:
            return GameContext.IN_BATTLE
        if cb2 in Addr.CB2_MAP_LOAD_SET:
            return GameContext.TRANSITIONING             # a map is loading (a warp or an edge crossing): not a menu, even with a stale MENU_OPEN byte (#402)

        if cb2 == Addr.CB2_OVERWORLD:
            locked = self.client.read8(Addr.FIELD_LOCKED) == 0x01      # the player cannot move; the game's own tasks and script status say why
            if locked:
                funcs = active_task_funcs(self.client)
                if funcs & Addr.MENU_TASKS:
                    return GameContext.IN_MENU
                if funcs & set(Addr.WARP_TASKS):
                    return GameContext.TRANSITIONING
            if self.script_running():
                return GameContext.DIALOG_OPEN       # NPC / sign / item text, or a scene
            return GameContext.TRANSITIONING if locked else GameContext.OVERWORLD

        menu_flag = self.client.read8(Addr.MENU_OPEN) != 0
        # Non-field, non-battle callback: a full-screen menu has its own callback
        # (Pokédex/Party/Bag/Option/…) AND sets MENU_OPEN; everything else here is
        # a warp/load/intro screen. The byte is not reliable INSIDE a screen: the Bag
        # zeroes it as soon as its cursor moves (advance_dialog then pressed A 40× in
        # the Bag), so a known full-screen menu's callback is enough on its own.
        if menu_flag or cb2 in Addr.FULLSCREEN_MENU_CB2:
            return GameContext.IN_MENU
        return GameContext.TRANSITIONING

    def trainer_approaching(self) -> bool:
        """A trainer has spotted the player and is walking up: a battle follows, whatever is pressed."""
        return Addr.TRAINER_SEES_TASK in active_task_funcs(self.client)

    def script_running(self) -> bool:
        """A map script (someone talking, a sign, a scene) has not ended yet: the game's own status, not the script's call depth. A script always holds the player still, and the
        status alone can be left over: after a battle that a script started (Rock Smash) it stays 1 while the player walks free, until the next script runs."""
        return self.client.read8(Addr.FIELD_LOCKED) == 0x01 and self.client.read8(Addr.SCRIPT_STATUS) != Addr.SCRIPT_IDLE

    def _decode_mon(self, raw: bytes, slot: int) -> PokemonStatus:
        """Decode one 100-byte Gen III party struct into a PokemonStatus.
        Works for gPlayerParty and gEnemyParty alike (identical struct)."""
        status_word = int.from_bytes(raw[0x50:0x54], "little")
        level       = raw[0x54]
        current_hp  = int.from_bytes(raw[0x56:0x58], "little")
        max_hp      = int.from_bytes(raw[0x58:0x5A], "little")

        species_id, species_name = 0, "Unknown"
        move_ids   = [0] * 4
        move_names = [""] * 4
        pp         = [0] * 4
        ivs, evs, ability_slot, friendship, held_item = (), (), 0, 0, 0
        valid, flags = True, raw[0x13]                  # BoxPokemon flags: bit0 isBadEgg · bit1 hasSpecies · bit2 isEgg

        if self.decrypt:
            try:
                valid = checksum_ok(raw)
                if not valid and (fixed := settled(raw)):
                    raw, valid = fixed, True
                valid = valid and not (flags & 1)
                sub = decrypt_substructs(raw)
                species_id   = parse_species(sub)
                species_name = SPECIES_NAMES.get(species_id) or (f"#{species_id}" if valid else "Unknown")      # a torn read must not pass for a Pokémon
                move_ids, pp = parse_moves(sub)
                move_names   = [MOVE_NAMES.get(m, f"move_{m}") if m else "" for m in move_ids]
                ivs, ability_slot = parse_ivs(sub)
                evs          = parse_evs(sub)
                friendship   = sub["G"][9]
                held_item    = int.from_bytes(sub["G"][2:4], "little")
            except Exception:
                # decryption failed — Tier 1 data still valid
                logger.warning("party mon decrypt failed for slot %d", slot, exc_info=True)

        nick = []
        for b in raw[8:18]:                      # nickname: 10 Gen III chars, 0xFF-terminated (unencrypted)
            if b == 0xFF:
                break
            nick.append(GEN3_CHARSET.get(b) or "")
        return PokemonStatus(
            slot=slot, level=level, current_hp=current_hp, max_hp=max_hp,
            status=decode_status(status_word), species_id=species_id,
            species_name=species_name, move_ids=move_ids, move_names=move_names, pp=pp,
            nickname="".join(nick).strip(),
            personality=int.from_bytes(raw[0:4], "little"),
            ot_id=int.from_bytes(raw[4:8], "little"),
            ivs=ivs, evs=evs, friendship=friendship, ability_slot=ability_slot, held_item=held_item,
            stats=tuple(int.from_bytes(raw[o:o + 2], "little") for o in (0x58, 0x5A, 0x5C, 0x5E, 0x60, 0x62)),
            valid=valid, is_egg=bool(flags & 4),
        )

    # Gen III internal species indices run 1..411 (Bulbasaur..Chimecho-era slots);
    # move ids top out ~354. A decode outside these is garbage, not a real Pokémon.
    _MAX_SPECIES = 411
    _MAX_MOVE_ID = 559

    @classmethod
    def _mon_plausible(cls, mon: "PokemonStatus") -> bool:
        return (1 <= mon.species_id <= cls._MAX_SPECIES
                and all(0 <= m <= cls._MAX_MOVE_ID for m in mon.move_ids))

    def read_party_fresh(self) -> list[PokemonStatus]:
        """The party exactly as memory holds it right now: no plausibility fallback to a previous read, no caching. For decisions that must not act on stale data."""
        return self._read_party_slots()

    def read_party(self) -> list[PokemonStatus]:
        party = self._read_party_slots()
        return self._with_fallback(party)

    def _read_party_slots(self) -> list[PokemonStatus]:
        party = []
        for slot in range(6):
            raw = self.client.read_range(Addr.PARTY_DATA + slot * 100, 100)
            if len(raw) < 100:
                continue
            # Empty slots have level 0 — skip them (no separate party-count address)
            if raw[0x54] == 0:
                continue
            party.append(self._decode_mon(raw, slot))
        return party

    # A slot whose read fails the integrity check is served from its last good read for this many read_party() calls, then it is returned as it is (valid=False).
    # (A whole-party freeze on one odd slot hid level-ups and HP changes in every other slot.)
    STALE_READS = 3

    def _with_fallback(self, party: list[PokemonStatus]) -> list[PokemonStatus]:
        # On the battle-load frame the encrypted substructs decrypt to nonsense, which made use_move fail with "not a known move" and the agent flail for a
        # step (#58). A slot is accepted when the game's own checksum passes (and the species / move ids are in range); otherwise only THAT slot falls back.
        from dataclasses import replace
        self._reads = self.__dict__.get("_reads", 0) + 1
        good = self.__dict__.setdefault("_slot_good", {})
        out, all_ok = [], True
        for mon in party:
            if mon.valid and self._mon_plausible(mon):
                good[mon.slot] = (mon, self._reads)
                out.append(mon)
                continue
            all_ok = False
            prev = good.get(mon.slot)
            out.append(replace(prev[0], stale=True) if prev and self._reads - prev[1] <= self.STALE_READS else replace(mon, valid=False))
        if all_ok:
            self._last_good_party = out
        return out

    # ── who is who in a battle ──────────────────────────────────────────────────────
    _CHOOSING = (Addr.CTRL_CHOOSE_ACTION, Addr.CTRL_CHOOSE_ACTION_ALT, Addr.CTRL_CHOOSE_MOVE)

    def is_double_battle(self) -> bool:
        return bool(self.client.read32(Addr.BATTLE_TYPE_FLAGS) & Addr.BATTLE_TYPE_DOUBLE)

    def battler_hp(self, index: int) -> int | None:
        """HP of gBattleMons[index]; None when nobody is there (an empty slot, or a place that stays empty because nobody is left to send)."""
        base = Addr.BATTLE_MON0_SPECIES + Addr.BATTLE_MON_SIZE * index
        if not self.client.read16(base) or not self.client.read16(base + 0x2C) or self.client.read8(Addr.ABSENT_BATTLERS) >> index & 1:
            return None
        return self.client.read16(base + 0x28)

    def battlers_down(self, side: int | None = None) -> list[int]:
        """Battlers of a DOUBLE battle at 0 HP whose faint is still playing or whose replacement is still to come. `side`: 0 = ours, 1 = the foe's."""
        return [b for b in range(4) if side in (None, b & 1) and self.battler_hp(b) == 0]

    def battler_choosing(self, index: int) -> bool:
        """The action / move menu is up for this battler of ours, and the engine is waiting for it (the controller alone goes stale)."""
        return (self.client.read32(Addr.BATTLE_MAIN_FUNC) == Addr.BATTLE_MAIN_ACTION_SELECT
                and self.client.read32(Addr.BATTLE_CTRL_FUNC + 4 * index) in self._CHOOSING and bool(self.battler_hp(index)))

    def our_battler(self) -> int:
        """Which of our battlers the game is dealing with: 0 in a single battle; in a double battle the one whose menu is up, the one a replacement is asked for, or the one
        that chose last (its Bag / party screen, the turn playing out)."""
        if not self.is_double_battle():
            self._acting = 0
            return 0
        if self.client.read32(Addr.GMAIN_CALLBACK2) == Addr.CB2_PARTY_MENU and (down := self.battlers_down(0)):
            self._acting = down[0]
            return self._acting
        for b in (0, 2):
            if self.battler_choosing(b):
                self._acting = b
                return b
        if not self.battler_hp(self._acting) and self.battler_hp(2 - self._acting):
            self._acting = 2 - self._acting
        return self._acting

    def foe_battler(self) -> int:
        """The foe an attack goes for: 1, or in a double battle 3 once the left-hand one is down (the game's own default target)."""
        return 3 if self.is_double_battle() and not self.battler_hp(1) and self.battler_hp(3) else 1

    def _our_base(self, battler: int | None) -> int:
        return Addr.BATTLE_MON0_SPECIES + Addr.BATTLE_MON_SIZE * (self.our_battler() if battler is None else battler)

    def read_active_battle_moves(self, battler: int | None = None) -> tuple[list[int], list[str], list[int]]:
        """The ACTIVE player battler's moves + PP from gBattleMons (`battler`: that one of ours) — the exact set the
        in-battle FIGHT menu shows and gMoveSelectionCursor indexes. Use this in battle
        instead of gPlayerParty[0], which is the LEAD and wrong once another mon is out (a
        switch, or a forced send-out after the lead faints — e.g. a caught Pidgey with only
        two moves, where indexing the lead's slots lands on an empty slot). Returns
        (move_ids, move_names, pp)."""
        base = self._our_base(battler)
        ids = [self.client.read16(base + 0x0C + 2 * i) for i in range(4)]   # moves @ +0x0C
        pp = [self.client.read8(base + 0x24 + i) for i in range(4)]         # pp    @ +0x24
        names = [MOVE_NAMES.get(m, f"move_{m}") if m else "" for m in ids]
        return ids, names, pp

    def read_battle_volatiles(self, battler: int = 0) -> dict:
        """Volatile conditions of a battler from gBattleMons[n].status2 (pokefirered STATUS2_*): wrapped (2-5
        turns: Wrap/Bind/Fire Spin/Clamp/Whirlpool), escape_prevention (Mean Look / Spider Web / Block),
        confused, infatuated, tormented, recharge, nightmare, cursed. Empty when no battle data."""
        st = self.client.read32(Addr.BATTLE_MON0_SPECIES + 0x58 * battler + Addr.BATTLE_MON_STATUS2)
        if st in (0, 0xFFFFFFFF):
            return {}
        out = {}
        if st & (0x7 << 13):
            out["wrapped"] = (st >> 13) & 0x7
        if st & (1 << 26):
            out["escape_prevention"] = True
        if st & 0x7:
            out["confused"] = True
        if st & (0xF << 16):
            out["infatuated"] = True
        if st & (1 << 31):
            out["tormented"] = True
        if st & (1 << 22):
            out["recharge"] = True
        if st & (1 << 27):
            out["nightmare"] = True
        if st & (1 << 28):
            out["cursed"] = True
        return out

    def is_trapped(self, battler: int = 0) -> bool:
        v = self.read_battle_volatiles(battler)
        return bool(v.get("wrapped") or v.get("escape_prevention"))

    def read_disabled_move(self, battler: int = 0) -> tuple[int, int]:
        """(move_id, turns_left) of the move Disable has locked for a battler, or (0, 0). The game
        refuses a disabled move at the FIGHT menu ("The move is disabled!") and leaves the menu
        up — a skill that just re-pressed A on it looped forever."""
        base = Addr.DISABLE_STRUCTS + Addr.DISABLE_STRUCT_SIZE * battler
        move = self.client.read16(base + 4)
        if not move:
            return 0, 0
        return move, self.client.read8(base + 0xB) & 0xF

    def read_active_battle_usable_pp(self) -> tuple[list[int], list[str], list[int], int | None, int]:
        """Active battler's (move_ids, names, pp, disabled_slot, disabled_turns) where `pp` has the
        DISABLED slot zeroed — so every consumer that ranks/validates moves by PP skips it for free."""
        ids, names, pp = self.read_active_battle_moves()
        dmove, turns = self.read_disabled_move(self.our_battler())
        slot = ids.index(dmove) if dmove and dmove in ids else None
        eff = list(pp)
        if slot is not None:
            eff[slot] = 0
        return ids, names, eff, slot, turns

    def read_battler(self, index: int) -> dict:
        """gBattleMons[index] (0 = ours, 1 = the foe; see sides()): the numbers a damage estimate needs — level, the computed stats,
        their stat stages (6 = neutral), HP, ability, personality. {} when the slot is empty."""
        base = Addr.BATTLE_MON0_SPECIES + 0x58 * index
        c = self.client
        if not c.read16(base):
            return {}
        return {"species": c.read16(base), "attack": c.read16(base + 0x02), "defense": c.read16(base + 0x04),
                "sp_attack": c.read16(base + 0x08), "sp_defense": c.read16(base + 0x0A),
                "attack_stage": c.read8(base + 0x19), "defense_stage": c.read8(base + 0x1A),
                "sp_attack_stage": c.read8(base + 0x1C), "sp_defense_stage": c.read8(base + 0x1D),
                "ability": c.read8(base + 0x20), "hp": c.read16(base + 0x28), "level": c.read8(base + 0x2A),
                "max_hp": c.read16(base + 0x2C), "personality": c.read32(base + 0x48)}

    def read_stat_stages(self, battler: int) -> dict[str, int]:
        """In-battle stat changes of gBattleMons[battler] as {label: -6..+6}, unchanged stats left out. {} when the slot is empty or
        the bytes are not stages (a battle still loading)."""
        base = Addr.BATTLE_MON0_SPECIES + 0x58 * battler
        if not self.client.read16(base):
            return {}
        raw = self.client.read_range(base + 0x19, 7)
        if len(raw) < 7 or any(b > 12 for b in raw):
            return {}
        labels = ("Attack", "Defense", "Speed", "Sp. Atk", "Sp. Def", "accuracy", "evasion")
        return {label: b - 6 for label, b in zip(labels, raw) if b != 6}

    def read_exp_getter(self) -> int | None:
        """The party index (0-5) of the Pokémon the battle is giving Exp to right now: the one a level-up's move is offered to. None outside a battle and once
        everybody has had their share. (0 before the first KO of a battle, when nobody is being given any.)"""
        base = self.client.read32(Addr.BATTLE_STRUCT_PTR)
        if not 0x02000000 <= base < 0x02040000:
            return None
        slot = self.client.read8(base + Addr.EXP_GETTER_OFFSET)
        return slot if slot < 6 else None

    def read_active_battle_species(self, battler: int | None = None) -> int:
        """Species of the active player battler (`battler`: that one of ours)."""
        return self.client.read16(self._our_base(battler))

    def read_active_battle_personality(self, battler: int | None = None) -> int:
        """Personality value of the active player battler: tells two Pokémon of one species apart."""
        return self.client.read32(self._our_base(battler) + 0x48)

    def read_active_battle_hp(self, battler: int | None = None) -> int:
        """Current HP of the active player battler."""
        return self.client.read16(self._our_base(battler) + 0x28)

    def read_party_slot_of(self, battler: int, party) -> int | None:
        """Index in `party` of one of our battlers (0 / 2), or None."""
        sp, pid = self.read_active_battle_species(battler), self.read_active_battle_personality(battler)
        hits = [i for i, p in enumerate(party) if sp and p.personality == pid]
        return next((i for i in hits if party[i].species_id == sp), hits[0] if hits else None)          # (Transform changes the species of the one that is out)

    def read_foe_battler(self) -> dict:
        """The foe's LIVE battler (gBattleMons[1], in a double battle [3] once that one is down; layout per pokefirered BattlePokemon): its moves (names), computed Atk /
        Spe / SpA and ability id. Right for a trainer's 2nd+ mon too (gEnemyParty[0] is only their first). {} when empty."""
        bm = Addr.BATTLE_MON0_SPECIES + Addr.BATTLE_MON_SIZE * self.foe_battler()
        c = self.client
        if not c.read16(bm):
            return {}
        ids = [c.read16(bm + 0x0C + 2 * i) for i in range(4)]
        return {"moves": tuple(MOVE_NAMES.get(m, "") for m in ids if m),
                "attack": c.read16(bm + 0x02), "speed": c.read16(bm + 0x06), "sp_attack": c.read16(bm + 0x08),
                "ability": c.read8(bm + 0x20)}

    def read_enemy_lead(self) -> PokemonStatus | None:
        """Decode the opponent's active Pokémon (gEnemyParty[0]) — the wild mon or
        the trainer's current lead. gEnemyParty is a fixed global (not DMA-relocated),
        600 bytes before gPlayerParty. Returns None if the slot is empty (no battle).
        Reads truth from memory so we never depend on the model to identify the foe."""
        raw = self.client.read_range(Addr.ENEMY_PARTY, 100)
        if len(raw) < 100 or raw[0x54] == 0:
            return None
        mon = self._sound_foe(self._decode_mon(raw, 0))
        # gEnemyParty[0] is only the trainer's FIRST mon: when a later one is out (Brock's Onix
        # after Geodude) it still showed the fainted Geodude — "Opponent: GEODUDE ... HP 0" for the
        # whole second fight, and 'foe fainted' while a healthy foe was swinging. The live battler
        # (gBattleMons[1]) is the truth for who is out and how much HP it has — but only once this battle
        # has filled it: while a battle is starting it still holds the LAST battle's foe (a hand-off then
        # read "a wild Wartortle L33 (HP 0/81)" for a Tentacool), so its personality must be in gEnemyParty.
        try:
            from dataclasses import replace
            bm = Addr.BATTLE_MON0_SPECIES + Addr.BATTLE_MON_SIZE * self.foe_battler()
            sp, lvl = self.client.read16(bm), self.client.read8(bm + 0x2A)
            mx = self.client.read16(bm + 0x2C)
            pid = self.client.read32(bm + 0x48)
            if sp and lvl and mx and self._in_enemy_party(pid):
                hp = self.client.read16(bm + 0x28)
                if sp != mon.species_id:
                    if pid == mon.personality and self.client.read32(bm + Addr.BATTLE_MON_STATUS2) & Addr.STATUS2_TRANSFORMED:
                        mon = replace(mon, true_id=mon.species_id, true_name=mon.species_name)      # a Ditto that transformed: still this Pokémon, in another form
                    mon = replace(mon, species_id=sp, species_name=SPECIES_NAMES.get(sp, f"#{sp}"),
                                  move_ids=[0] * 4, move_names=[""] * 4, pp=[0] * 4)
                mon = replace(mon, current_hp=hp, max_hp=mx, level=lvl)
        except Exception:
            pass
        return mon

    def _sound_foe(self, mon: PokemonStatus) -> PokemonStatus:
        """`mon`, or — when its data block could not be read whole this frame — what the last good read of the SAME Pokémon said, with the HP and level of now (they are not encrypted).
        A species number no Pokémon has never leaves here as a name: the foe is "Unknown" for that frame, unless the live battler says who it is."""
        from dataclasses import replace
        if mon.valid and self._mon_plausible(mon):
            self._foe_good = mon
            return mon
        good = self.__dict__.get("_foe_good")
        if good is not None and (good.personality, good.ot_id) == (mon.personality, mon.ot_id):
            return replace(good, current_hp=mon.current_hp, max_hp=mon.max_hp, level=mon.level, status=mon.status, stale=True)
        if mon.species_id not in SPECIES_NAMES:
            return replace(mon, species_id=0, species_name="Unknown", move_ids=[0] * 4, move_names=[""] * 4, pp=[0] * 4)
        return mon

    def _in_enemy_party(self, personality: int) -> bool:
        """Is a Pokémon with this personality value in gEnemyParty (the party of the battle at hand)?"""
        raw = self.client.read_range(Addr.ENEMY_PARTY, 600)
        return any(raw[i + 0x54] and int.from_bytes(bytes(raw[i:i + 4]), "little") == personality for i in range(0, 600, 100))

    def ability_of(self, mon: PokemonStatus) -> int:
        """The ability id of a Pokémon that is not out yet (the live battler carries its own): the ROM's species table and the Pokémon's ability slot, as the game picks it. 0 when unknown."""
        if not 0 < mon.species_id <= self._MAX_SPECIES:
            return 0
        try:
            return self.client.read8(Addr.SPECIES_INFO + Addr.SPECIES_INFO_SIZE * mon.species_id + Addr.SPECIES_ABILITIES + (1 if mon.ability_slot else 0))
        except Exception:
            return 0

    def read_next_foe(self) -> "PokemonStatus | None":
        """The trainer's NEXT Pokémon — the one the 'X is about to use Y! Will you change POKéMON?' box (Battle Style SHIFT) names. The game has already picked it
        when the box is up (gBattleTextBuff2 = [0xFD, 7, battler, gEnemyParty index, 0xFF]); the party index decodes it from gEnemyParty. None when the buffer
        is not that message, the slot is empty or already fainted. Only meaningful while the prompt is live (the buffer is stale otherwise)."""
        try:
            buf = self.client.read_range(Addr.BATTLE_TEXT_BUFF2, 5)
            if len(buf) < 5 or buf[0] != 0xFD or buf[1] != 7 or buf[4] != 0xFF or buf[3] > 5:
                return None
            raw = self.client.read_range(Addr.ENEMY_PARTY + 100 * buf[3], 100)
            if len(raw) < 100 or raw[0x54] == 0:
                return None
            mon = self._decode_mon(raw, 0)
            mon.ability = self.ability_of(mon)
            return mon if mon.current_hp > 0 else None
        except Exception:
            return None

    def read_trainer_opponent(self) -> tuple[int, str, str] | None:
        """(trainer id, class name, name) of the trainer being battled, straight from the ROM's trainer table — e.g. (411, 'ELITE FOUR', 'BRUNO').
        None outside a trainer battle and for opponents that are not in the table (link, Trainer Tower)."""
        c = self.client
        flags = c.read32(Addr.BATTLE_TYPE_FLAGS)
        if not flags & 0x08 or flags & Addr.BATTLE_TYPE_NO_ROM_TRAINER:
            return None
        tid = c.read16(Addr.TRAINER_OPPONENT)
        if not 0 < tid < Addr.TRAINER_COUNT:
            return None
        raw = c.read_range(Addr.TRAINERS_TABLE + 40 * tid, 16)
        if len(raw) < 16:
            return None

        def text(b: bytes) -> str:
            return "".join((GEN3_CHARSET.get(x) or "") for x in b.split(b"\xff")[0]).strip()

        cls = text(c.read_range(Addr.TRAINER_CLASS_NAMES + 13 * raw[1], 13))
        return tid, cls, text(raw[4:16])

    def read_wild_shiny(self) -> "PokemonStatus | None":
        """The SHINY wild Pokémon in front of us (still standing), or None — no battle, a trainer's, or an ordinary foe."""
        try:
            if self.detect_context() != GameContext.IN_BATTLE or self.client.read32(Addr.BATTLE_TYPE_FLAGS) & Addr.BATTLE_TYPE_TRAINER:
                return None
            foe = self.read_enemy_lead()
        except Exception:
            return None
        return foe if foe and foe.max_hp and foe.current_hp > 0 and foe.is_shiny else None

    _FACING = {1: "Down", 2: "Up", 3: "Left", 4: "Right"}        # gObjectEvents[0].facingDirection: DIR_SOUTH, NORTH, WEST, EAST

    def read_player_facing(self) -> str | None:
        """The button name ('Up'/'Down'/'Left'/'Right') the player is facing, or None. Needed to face a WALKABLE tile (a hidden item): pressing the direction you
        already face steps onto the tile instead of turning."""
        return self._FACING.get(self.client.read8(Addr.OW_PLAYER + 0x18) & 0x0F)

    def read_foe_trainer_items(self) -> list[int]:
        """The item ids the foe's trainer has left to use in this battle ([] when there are none, or no battle has set the list up)."""
        resources = self.client.read32(Addr.BATTLE_RESOURCES_PTR)
        if not 0x02000000 <= resources < 0x02040000:
            return []
        history = self.client.read32(resources + 0x18)
        if not 0x02000000 <= history < 0x02040000:
            return []
        return [item for i in range(4) if (item := self.client.read16(history + 0x24 + 2 * i))]

    def read_enemy_party(self) -> list[PokemonStatus]:
        """The opponent's whole team (gEnemyParty[0..5], empty slots dropped) — HP as stored in the party structs, so the mon that is
        out right now may be stale until it leaves the field; use it to COUNT what a trainer has left, not to read the live foe."""
        raw = self.client.read_range(Addr.ENEMY_PARTY, 600)
        out = []
        for i in range(6):
            chunk = raw[i * 100:(i + 1) * 100]
            if len(chunk) < 100 or chunk[0x54] == 0:
                continue
            try:
                out.append(self._decode_mon(chunk, 0))
            except Exception:
                continue
        return out

    def read_key_item_count(self) -> int:
        """Number of occupied key-item slots in the bag. The key-item event fires when this increases."""
        return len(self.read_key_items())

    def _encryption_key(self) -> int:
        """gSaveBlock2->encryptionKey (u32) — XORs money and item quantities."""
        sb2 = self.client.read32(Addr.SAVEBLOCK2_PTR)
        if not self._valid_ewram_ptr(sb2):
            return 0
        return self.client.read32(sb2 + Addr.ENCRYPTION_KEY_OFFSET)

    def _save_key(self) -> int | None:
        """The save's encryption key, or None while SaveBlock2 is unreadable (title screen, reset, a transition frame). `_encryption_key()` answers 0 then, and decrypting with key 0 turns
        "cannot read" into a plausible-looking number (an encrypted stat, an empty bag): every reader that decrypts must go through this and fall back like it does for SaveBlock1 (#469)."""
        sb2 = self.client.read32(Addr.SAVEBLOCK2_PTR)
        if not self._valid_ewram_ptr(sb2):
            return None
        return self.client.read32(sb2 + Addr.ENCRYPTION_KEY_OFFSET)

    def read_money(self) -> int:
        """Player money (¥). Stored as u32 ^ encryptionKey. Returns 0 if the save
        pointers aren't live (title/transition)."""
        sb1 = self.client.read32(Addr.SAVEBLOCK1_PTR)
        if not self._valid_ewram_ptr(sb1):
            return self._cache.get("money", 0)
        key = self._save_key()
        if key is None:
            return self._cache.get("money", 0)
        val = self.client.read32(sb1 + Addr.MONEY_OFFSET) ^ key
        if 0 <= val <= 999_999:
            self._cache["money"] = val
            return val
        return self._cache.get("money", 0)               # a failed decrypt (wrong key mid-transition) is not "no money"

    def read_coins(self) -> int:
        """Game Corner coins (the Coin Case). A u16 at SaveBlock1 + 0x294, XOR'd with the low half of the encryption key."""
        sb1 = self.client.read32(Addr.SAVEBLOCK1_PTR)
        if not self._valid_ewram_ptr(sb1):
            return self._cache.get("coins", 0)
        key = self._save_key()
        if key is None:
            return self._cache.get("coins", 0)
        val = self.client.read16(sb1 + Addr.COINS_OFFSET) ^ (key & 0xFFFF)
        if 0 <= val <= 9999:
            self._cache["coins"] = val
            return val
        return self._cache.get("coins", 0)

    def read_bag(self) -> dict[int, int]:
        """Return {item_id: quantity} across the Items and Poké Balls pockets (quantities are XOR'd with the low 16 bits of the encryption key; empty slots are
        skipped). Key items are counted separately (read_key_item_count) — they have no meaningful quantity."""
        bag: dict[int, int] = {}
        for off, slots in ((Addr.ITEMS_OFFSET, Addr.ITEMS_SLOTS), (Addr.BALLS_OFFSET, Addr.BALLS_SLOTS)):
            bag.update(self._read_pocket(off, slots))
        return bag

    def read_inventory(self) -> dict[int, int]:
        """{item_id: quantity} over EVERY pocket — Items, Poké Balls, TM Case, Berry Pouch, and each key item as 1. read_bag() is what the first two hold (to use, throw or sell); this is
        what the player HAS, for telling what was just picked up (a TM or berry went unnamed because only those two were compared)."""
        have = dict(self.read_bag())
        for pocket in (self.read_tmhm_pocket(), self.read_berries_pocket(), [(iid, 1) for iid in self.read_key_items()]):
            for iid, qty in pocket:
                have[iid] = have.get(iid, 0) + qty
        return have

    def count_item(self, item_id: int) -> int:
        """How many of `item_id` the player holds, in the Items / Poké Balls pockets or the TM case."""
        n = self.read_bag().get(item_id, 0)
        return n or dict(self.read_tmhm_pocket()).get(item_id, 0)

    def read_items_pocket(self) -> list[tuple[int, int]]:
        """The Items pocket as an ORDERED [(item_id, quantity)] list, in the same slot order the in-game list displays (compacted — empties skipped).
        use_item needs the order to navigate the bag list cursor to a specific item."""
        return self._read_pocket(Addr.ITEMS_OFFSET, Addr.ITEMS_SLOTS)

    def read_berries_pocket(self) -> list[tuple[int, int]]:
        """The Berry Pouch as an ORDERED [(item_id, quantity)] list (the game sorts it by id when the pouch opens)."""
        return self._read_pocket(Addr.BERRIES_OFFSET, Addr.BERRIES_SLOTS)

    def read_balls_pocket(self) -> list[tuple[int, int]]:
        """The Poké Balls pocket as an ORDERED [(item_id, quantity)] list, in the order the in-game list displays — catch() walks the list cursor to a named ball."""
        return self._read_pocket(Addr.BALLS_OFFSET, Addr.BALLS_SLOTS)

    def read_item_ball_tiles(self) -> list[tuple[int, int]]:
        """Grid coords of item balls currently on screen — loaded object events whose graphicsId is the item-ball sprite. A collected ball's flag suppresses
        its spawn, so this lists exactly the UNcollected balls nearby (the pickup skill walks to each and presses A). Balls that hold a Pokémon are not items (read_pokemon_balls)."""
        balls = self.read_objects_by_gfx((Addr.OBJ_GFX_ITEM_BALL,))
        held = self._pokemon_ball_tiles(balls)
        return [b for b in balls if tuple(b) not in held]

    def _pokemon_ball_tiles(self, balls) -> dict:
        """{tile: species} of the balls on this map that hold a Pokémon. The map is only read when a ball lies on one of the few tiles in question."""
        if not any(tuple(b) in tiles for tiles in Addr.POKEMON_BALLS.values() for b in balls):
            return {}
        return Addr.POKEMON_BALLS.get(tuple(self.read_current_map()), {})

    def read_pokemon_balls(self) -> dict[tuple[int, int], str]:
        """{tile: species} of the balls in view that hold a Pokémon: a starter in Oak's Lab, the Celadon Eevee, the Dojo's Hitmonlee and Hitmonchan."""
        balls = self.read_objects_by_gfx((Addr.OBJ_GFX_ITEM_BALL,))
        held = self._pokemon_ball_tiles(balls)
        return {tuple(b): held[tuple(b)] for b in balls if tuple(b) in held}

    def _read_pocket(self, offset: int, slots: int) -> list[tuple[int, int]]:
        sb1 = self.client.read32(Addr.SAVEBLOCK1_PTR)
        if not self._valid_ewram_ptr(sb1):
            return list(self._cache.get(("pocket", offset), []))
        key = self._save_key()
        if key is None:                                   # SaveBlock2 unreadable: the last good pocket, never an "empty bag" that would also overwrite it
            return list(self._cache.get(("pocket", offset), []))
        k16 = key & 0xFFFF
        out: list[tuple[int, int]] = []
        try:
            raw = self.client.read_range(sb1 + offset, slots * 4)
        except Exception:
            logger.warning("pocket read failed", exc_info=True)
            return []
        for i in range(0, len(raw) - 3, 4):
            iid = raw[i] | (raw[i + 1] << 8)
            if iid == 0:
                continue
            qty = (raw[i + 2] | (raw[i + 3] << 8)) ^ k16
            if 0 < qty <= 999:
                out.append((iid, qty))
        self._cache[("pocket", offset)] = list(out)
        return out

    def read_var(self, n: int) -> int:
        """Script variable `n` (0x4000+: VAR_TEMP_0 = 0x4000, ...). 0 when SaveBlock1 isn't readable."""
        sb1 = self.client.read32(Addr.SAVEBLOCK1_PTR)
        if not self._valid_ewram_ptr(sb1):
            return self._cache.get(("var", n), 0)
        v = self.client.read16(sb1 + Addr.VARS_OFFSET + (n - 0x4000) * 2)
        self._cache[("var", n)] = v
        return v

    BOX_COUNT, BOX_SLOTS, BOXMON_SIZE = 14, 30, 80

    def _storage_ptr(self) -> int:
        ptr = self.client.read32(Addr.POKEMON_STORAGE_PTR)
        return ptr if 0x02000000 <= ptr < 0x02040000 else 0

    def read_current_box(self) -> int | None:
        base = self._storage_ptr()
        return self.client.read8(base) if base else None

    def _decode_box_mon(self, raw80: bytes, box: int, slot: int) -> dict | None:
        raw = raw80 + bytes(20)
        if len(raw80) < self.BOXMON_SIZE or not any(raw[:80]):
            return None
        try:
            if not checksum_ok(raw):
                raw = settled(raw) or raw
            sub = decrypt_substructs(raw)
            sid = parse_species(sub)
            if not (1 <= sid <= self._MAX_SPECIES):
                return None
            ids, _pp = parse_moves(sub)
            exp = int.from_bytes(sub["G"][4:8], "little")
            ivs, ability_slot = parse_ivs(sub)
            evs = parse_evs(sub)
        except Exception:
            return None
        from knowledge.growth import level_from_exp
        nick = []
        for b in raw[8:18]:
            if b == 0xFF:
                break
            nick.append(GEN3_CHARSET.get(b) or "")
        return {"box": box, "slot": slot, "species_id": sid, "species_name": SPECIES_NAMES.get(sid, f"#{sid}"),
                "nickname": "".join(nick).strip(), "level": level_from_exp(sid, exp),
                "move_names": [MOVE_NAMES.get(m, "") for m in ids if m],
                "personality": int.from_bytes(raw[0:4], "little"), "ivs": ivs, "evs": evs,
                "friendship": sub["G"][9], "ability_slot": ability_slot,
                "held_item": int.from_bytes(sub["G"][2:4], "little")}

    def read_boxes(self) -> list[dict]:
        """Every occupied PC slot, box by box (one memory read per box)."""
        base = self._storage_ptr()
        if not base:
            return []
        out = []
        size = self.BOX_SLOTS * self.BOXMON_SIZE
        for b in range(self.BOX_COUNT):
            blob = bytes(self.client.read_range(base + 4 + b * size, size))
            for sl in range(self.BOX_SLOTS):
                mon = self._decode_box_mon(blob[sl * self.BOXMON_SIZE:(sl + 1) * self.BOXMON_SIZE], b, sl)
                if mon:
                    out.append(mon)
        return out

    def read_stored_species(self) -> set[int]:
        """Species ids of everything in the PC boxes (~3 ms): the catch policy must know a copy is already stored."""
        try:
            return {m["species_id"] for m in self.read_boxes()}
        except Exception:
            logger.warning("PC species read failed", exc_info=True)
            return set()

    KANTO_DEX = 151
    NATIONAL_IDS = 251            # internal species id == national number up to Celebi

    def read_pokedex(self) -> tuple[int, int]:
        """(owned, seen) counts for the 151 Kanto species (national dex numbers 1-151 = bits 0-150), or (0, 0)."""
        sb2 = self.client.read32(Addr.SAVEBLOCK2_PTR)
        if not self._valid_ewram_ptr(sb2):
            return self._cache.get("dex_counts", (0, 0))

        def count(off):
            raw = self.client.read_range(sb2 + off, 19)         # 152 bits cover Kanto
            bits = sum(bin(b).count("1") for b in raw[:18]) + bin(raw[18] & 0x7F).count("1")
            return min(bits, self.KANTO_DEX)
        counts = (count(Addr.DEX_OWNED_OFFSET), count(Addr.DEX_SEEN_OFFSET))
        self._cache["dex_counts"] = counts
        return counts

    def read_dex_owned_ids(self) -> set:
        """The set of Kanto species ids (1-151) registered as CAUGHT."""
        sb2 = self.client.read32(Addr.SAVEBLOCK2_PTR)
        if not self._valid_ewram_ptr(sb2):
            return set(self._cache.get("dex_owned_ids", set()))
        raw = self.client.read_range(sb2 + Addr.DEX_OWNED_OFFSET, 19)
        owned = {n + 1 for n in range(self.KANTO_DEX) if raw[n >> 3] >> (n & 7) & 1}
        self._cache["dex_owned_ids"] = set(owned)
        return owned

    def read_dex_national_ids(self) -> set:
        """National dex numbers (1-386) registered as CAUGHT."""
        sb2 = self.client.read32(Addr.SAVEBLOCK2_PTR)
        if not self._valid_ewram_ptr(sb2):
            return set(self._cache.get("dex_national_ids", set()))
        raw = self.client.read_range(sb2 + Addr.DEX_OWNED_OFFSET, 49)
        owned = {n + 1 for n in range(386) if raw[n >> 3] >> (n & 7) & 1}
        self._cache["dex_national_ids"] = set(owned)
        return owned

    def read_roamer(self) -> dict | None:
        """The roaming legendary: {'species', 'hp', 'level', 'active', 'map'} (map is (bank, id); meaningful while active). None when SaveBlock1 isn't readable."""
        sb1 = self.client.read32(Addr.SAVEBLOCK1_PTR)
        if not self._valid_ewram_ptr(sb1):
            return None
        base = sb1 + Addr.ROAMER_OFFSET
        return {"species": self.client.read16(base + 8), "hp": self.client.read16(base + 0xA), "level": self.client.read8(base + 0xC),
                "active": bool(self.client.read8(base + 0x13)),
                "map": (self.client.read8(Addr.ROAMER_LOCATION), self.client.read8(Addr.ROAMER_LOCATION + 1))}

    def read_dex_owned(self, species_id: int) -> bool | None:
        """Is this species already registered as CAUGHT in the Pokédex? (Kanto and Johto: internal id == national
        number for 1-251.) None when unreadable or above 251 (Hoenn's internal ids are not national numbers)."""
        if not (1 <= species_id <= self.NATIONAL_IDS):
            return None
        sb2 = self.client.read32(Addr.SAVEBLOCK2_PTR)
        if not self._valid_ewram_ptr(sb2):
            return None
        n = species_id - 1
        return bool(self.client.read8(sb2 + Addr.DEX_OWNED_OFFSET + (n >> 3)) >> (n & 7) & 1)

    def read_party_exp(self) -> list[int]:
        """The experience points of each party member (the Growth substruct's exp, +4): a progress signal finer than the level — a grind earns exp long before a level shows. [] on a read hiccup."""
        try:
            n = min(self.client.read8(Addr.PARTY_COUNT), 6)
            raw = self.client.read_range(Addr.PARTY_DATA, 100 * n)
            mons = [bytes(raw[i * 100:(i + 1) * 100]) for i in range(n)]
            return [int.from_bytes(decrypt_substructs(m if checksum_ok(m) else settled(m) or m)["G"][4:8], "little") for m in mons]
        except Exception:
            logger.warning("party exp read failed", exc_info=True)
            return []

    def read_dex_owned_national(self, number: int) -> bool | None:
        """Is national dex number `number` (1-386) registered as CAUGHT? Internal species id == national number up to 251 (Johto's Raikou, Entei, Suicune are 243-245). None when unreadable."""
        if not (1 <= number <= Addr.DEX_NATIONAL):
            return None
        sb2 = self.client.read32(Addr.SAVEBLOCK2_PTR)
        if not self._valid_ewram_ptr(sb2):
            return None
        n = number - 1
        return bool(self.client.read8(sb2 + Addr.DEX_OWNED_OFFSET + (n >> 3)) >> (n & 7) & 1)

    def read_game_stat(self, index: int) -> int | None:
        """gSaveBlock1.gameStats[index] (constants/game_stat.h; XOR'd with the encryption key like money). None when unreadable."""
        sb1 = self.client.read32(Addr.SAVEBLOCK1_PTR)
        key = self._save_key()
        if not self._valid_ewram_ptr(sb1) or key is None or not (0 <= index < 64):
            return None
        return self.client.read32(sb1 + Addr.GAME_STATS_OFFSET + 4 * index) ^ key

    def read_flag(self, n: int) -> bool:
        """A gSaveBlock1 event/system flag (relocation-safe)."""
        sb1 = self.client.read32(Addr.SAVEBLOCK1_PTR)
        if not self._valid_ewram_ptr(sb1):
            return self._cache.get(("flag", n), False)
        v = bool(self.client.read8(sb1 + Addr.FLAGS_OFFSET + (n >> 3)) >> (n & 7) & 1)
        self._cache[("flag", n)] = v
        return v

    def read_tmhm_pocket(self) -> list[tuple[int, int]]:
        """TMs/HMs the player owns as ordered [(item_id, qty)] — the TM Case list order."""
        return self._read_pocket(Addr.TMHM_OFFSET, Addr.TMHM_SLOTS)

    def read_key_items(self) -> list[int]:
        """Key item ids in bag-list order (compacted)."""
        sb1 = self.client.read32(Addr.SAVEBLOCK1_PTR)
        if not self._valid_ewram_ptr(sb1):
            return list(self._cache.get("key_items", []))
        raw = self.client.read_range(sb1 + Addr.KEY_ITEMS_OFFSET, Addr.KEY_ITEMS_SLOTS * 4)
        ids = [raw[i] | (raw[i + 1] << 8) for i in range(0, len(raw) - 3, 4)]
        out = [i for i in ids if i]
        self._cache["key_items"] = list(out)
        return out

    def read_object_templates(self) -> list[tuple[int, int, int, int, int]]:
        """[(localId, graphicsId, x, y, flagId)] of EVERY object event this map places (gSaveBlock1->objectEventTemplates, 64 × 24 bytes at +0x8E0: localId u8, graphicsId u8,
        kind u8, x/y s16 at +4/+6, flagId u16 at +20; the first gMapHeader.events->objectEventCount of them), in plain grid coords — unlike read_objects_by_gfx it also sees objects far off screen (the game only spawns those near the camera).
        An object whose flagId is set is hidden. Empty on a read hiccup."""
        sb1 = self.client.read32(Addr.SAVEBLOCK1_PTR)
        if not self._valid_ewram_ptr(sb1):
            return []
        try:
            raw = self.client.read_range(sb1 + Addr.OBJECT_TEMPLATES_OFFSET, Addr.OBJECT_TEMPLATES_COUNT * Addr.OBJECT_TEMPLATE_SIZE)
        except Exception:
            logger.warning("object template read failed", exc_info=True)
            return []
        try:                                                                   # only the first gMapHeader.events->objectEventCount slots are this map's: the rest are a previous map's leftovers
            events = self.client.read32(Addr.MAP_HEADER + 0x04)
            if not (0x02000000 <= events < 0x03100000 or 0x08000000 <= events < 0x0A000000):
                return []
            count = min(self.client.read8(events), Addr.OBJECT_TEMPLATES_COUNT)
        except Exception:
            return []
        out = []
        size = Addr.OBJECT_TEMPLATE_SIZE
        for i in range(count):
            o = raw[i * size:(i + 1) * size]
            if len(o) < size or not o[0] or o[2] == 1:                         # localId 0: unused; kind 1 = a CLONE of a neighbouring map's object (it stands on that map)
                continue
            x = o[4] | (o[5] << 8)
            y = o[6] | (o[7] << 8)
            x = x - 65536 if x >= 32768 else x
            y = y - 65536 if y >= 32768 else y
            out.append((o[0], o[1], x, y, o[20] | (o[21] << 8)))
        return out

    def read_map_objects_by_gfx(self, gfx_ids) -> list[tuple[int, int]]:
        """Grid coords of this map's objects with a graphicsId in gfx_ids that are still in place (their hide flag clear) — the whole map, on screen or not."""
        ids = set(gfx_ids)
        return [(x, y) for _l, g, x, y, flag in self.read_object_templates() if g in ids and not (flag and self.read_flag(flag))]

    def read_boulder_tiles(self) -> list[tuple[int, int]]:
        """Where this map's Strength boulders stand NOW: a loaded one at its live tile (it may have been pushed), the rest where the map places them."""
        live, stride = {}, Addr.OBJECT_EVENT_STRIDE
        try:
            raw = self.client.read_range(Addr.OBJECT_EVENTS, Addr.OBJECT_EVENT_COUNT * stride)
            here = tuple(self.read_current_map())
            for i in range(Addr.OBJECT_EVENT_COUNT):
                o = raw[i * stride:(i + 1) * stride]
                if len(o) == stride and o[0] & 1 and o[Addr.OBJECT_GFX_OFFSET] == Addr.OBJ_GFX_BOULDER and (o[0x0A], o[0x09]) == here:       # mapGroup / mapNum: a neighbour map's are loaded too
                    live[o[Addr.OBJECT_LOCALID_OFFSET]] = (int.from_bytes(o[0x10:0x12], "little", signed=True) - Addr.OBJECT_COORD_OFFSET,
                                                           int.from_bytes(o[0x12:0x14], "little", signed=True) - Addr.OBJECT_COORD_OFFSET)
        except Exception:
            logger.warning("boulder read failed", exc_info=True)
        placed = {lid: (x, y) for lid, g, x, y, flag in self.read_object_templates() if g == Addr.OBJ_GFX_BOULDER and not (flag and self.read_flag(flag))}
        return sorted({**placed, **live}.values())

    def read_objects_by_gfx(self, gfx_ids) -> list[tuple[int, int]]:
        """Grid coords of loaded, active object events whose graphicsId is in gfx_ids (Cut trees / Rock Smash rocks / Strength boulders / item balls).
        currentCoords are grid coord + 7, like NPCs. The whole object table is read in ONE call. Empty on any read hiccup (never crashes the caller)."""
        ids = set(gfx_ids)
        out: list[tuple[int, int]] = []
        stride = Addr.OBJECT_EVENT_STRIDE
        try:
            raw = self.client.read_range(Addr.OBJECT_EVENTS, Addr.OBJECT_EVENT_COUNT * stride)
            for i in range(Addr.OBJECT_EVENT_COUNT):
                o = raw[i * stride:(i + 1) * stride]
                if len(o) < stride or not (o[0] & 1):                       # not active
                    continue
                if o[Addr.OBJECT_GFX_OFFSET] not in ids:
                    continue
                x = o[0x10] | (o[0x11] << 8)
                y = o[0x12] | (o[0x13] << 8)
                x = x - 65536 if x >= 32768 else x
                y = y - 65536 if y >= 32768 else y
                out.append((x - Addr.OBJECT_COORD_OFFSET, y - Addr.OBJECT_COORD_OFFSET))
        except Exception:
            logger.warning("object read failed", exc_info=True)
            return []
        return out

    # Wild places the game types as routes but refuses the VS Seeker in by name (FieldUseFunc_VsSeeker): Viridian Forest, Mt. Ember, Berry Forest, Pattern Bush.
    _NO_VS_SEEKER = frozenset({(1, 0), (1, 97), (1, 109), (1, 121)})

    def vs_seeker_allowed(self) -> bool:
        """Does the game let the VS Seeker be used on this map (a route or a town, never indoors or in a cave)?"""
        return self.client.read8(Addr.MAP_HEADER + Addr.MAP_HEADER_TYPE) in (1, 2, 3) and tuple(self.read_current_map()) not in self._NO_VS_SEEKER

    def read_vs_seeker(self) -> dict:
        """The VS Seeker's state from gSaveBlock1: {'bag_steps': 0-100 (100 = charged, usable), 'charge_steps': 0-100 (steps since a use that found rematches; at 100 they are withdrawn),
        'ready': {localId: rung}} — the NPCs (by localId on the current map) who now want a rematch and the ladder rung each will fight. Empty/zero on a read hiccup."""
        sb1 = self.client.read32(Addr.SAVEBLOCK1_PTR)
        if not self._valid_ewram_ptr(sb1):
            return {"bag_steps": 0, "charge_steps": 0, "ready": {}}
        try:
            steps = self.client.read16(sb1 + Addr.VSSEEKER_STEPS_OFFSET)
            raw = self.client.read_range(sb1 + Addr.VSSEEKER_TABLE_OFFSET, Addr.VSSEEKER_TABLE_SLOTS)
        except Exception:
            logger.warning("vs seeker read failed", exc_info=True)
            return {"bag_steps": 0, "charge_steps": 0, "ready": {}}
        return {"bag_steps": steps & 0xFF, "charge_steps": steps >> 8, "ready": {i: v for i, v in enumerate(raw) if v}}

    def read_objects_by_local(self, map_key=None) -> dict[int, tuple[int, int]]:
        """{localId: (x, y)} of the loaded, active NPC object events (grid coords); the player (localId 0xFF) is left out. With `map_key` = (bank, id), only that map's objects —
        a neighbouring map's objects are loaded at the seams too, and localIds repeat between maps (ObjectEvent: localId +8, mapNum +9, mapGroup +10)."""
        out: dict[int, tuple[int, int]] = {}
        stride = Addr.OBJECT_EVENT_STRIDE
        try:
            raw = self.client.read_range(Addr.OBJECT_EVENTS, Addr.OBJECT_EVENT_COUNT * stride)
        except Exception:
            logger.warning("object read failed", exc_info=True)
            return out
        for i in range(Addr.OBJECT_EVENT_COUNT):
            o = raw[i * stride:(i + 1) * stride]
            if len(o) < stride or not (o[0] & 1) or (o[2] & 1):                 # not active / the player
                continue
            if map_key is not None and (o[Addr.OBJECT_LOCALID_OFFSET + 2], o[Addr.OBJECT_LOCALID_OFFSET + 1]) != tuple(map_key):
                continue
            x = o[0x10] | (o[0x11] << 8)
            y = o[0x12] | (o[0x13] << 8)
            x = x - 65536 if x >= 32768 else x
            y = y - 65536 if y >= 32768 else y
            out[o[Addr.OBJECT_LOCALID_OFFSET]] = (x - Addr.OBJECT_COORD_OFFSET, y - Addr.OBJECT_COORD_OFFSET)
        return out

    def read_fame_checker(self) -> dict[int, set[int]]:
        """{person index 0-15: {flavor text indexes 0-5 the player owns}} from gSaveBlock1.fameChecker (the Gossip Checker achievement wants all 96). Empty sets on a read hiccup."""
        sb1 = self.client.read32(Addr.SAVEBLOCK1_PTR)
        if not self._valid_ewram_ptr(sb1):
            return {i: set() for i in range(Addr.FAMECHECKER_PERSONS)}
        try:
            raw = self.client.read_range(sb1 + Addr.FAMECHECKER_OFFSET, Addr.FAMECHECKER_PERSONS * 2)
        except Exception:
            logger.warning("fame checker read failed", exc_info=True)
            return {i: set() for i in range(Addr.FAMECHECKER_PERSONS)}
        out = {}
        for i in range(Addr.FAMECHECKER_PERSONS):
            word = raw[2 * i] | (raw[2 * i + 1] << 8)
            out[i] = {n for n in range(6) if (word >> (2 + n)) & 1}
        return out

    def read_trainer_tower(self) -> list[dict]:
        """The four Trainer Tower challenge records (Single, Double, Knockout, Mixed) from gSaveBlock1.trainerTower: {'prize': the Owner's prize was received (the challenge is won),
        'floors': floors cleared in the current/last attempt, 'best': best time in frames (215999 = none)}. All-empty on a read hiccup."""
        empty = [{"prize": False, "floors": 0, "best": 215999} for _ in range(Addr.TRAINER_TOWER_TYPES)]
        sb1 = self.client.read32(Addr.SAVEBLOCK1_PTR)
        if not self._valid_ewram_ptr(sb1):
            return empty
        try:
            raw = self.client.read_range(sb1 + Addr.TRAINER_TOWER_OFFSET, Addr.TRAINER_TOWER_STRIDE * Addr.TRAINER_TOWER_TYPES)
        except Exception:
            logger.warning("trainer tower read failed", exc_info=True)
            return empty
        out = []
        for i in range(Addr.TRAINER_TOWER_TYPES):
            r = raw[i * Addr.TRAINER_TOWER_STRIDE:(i + 1) * Addr.TRAINER_TOWER_STRIDE]
            out.append({"prize": bool(r[10] & 1), "floors": r[8], "best": int.from_bytes(r[4:8], "little")})
        return out

    def is_biking(self) -> bool:
        """gPlayerAvatar.flags bit1 (Mach Bike) or bit2 (Acro Bike): the player is on the Bicycle."""
        return bool(self.client.read8(Addr.PLAYER_AVATAR_FLAGS) & 0x06)

    def is_surfing(self) -> bool:
        return bool(self.client.read8(Addr.PLAYER_AVATAR_FLAGS) & Addr.AVATAR_SURFING)

    def read_player_pos(self) -> tuple[int, int]:
        """
        Read live player tile coordinates via the DMA-protected map block.
        DataCrystal: [0x03005008]+0x000 = Camera X (= player tile X),
                     [0x03005008]+0x002 = Camera Y (= player tile Y).
        The block address changes on every map transition — always deref
        PLAYER_PTR rather than caching the resolved address. On a non-gameplay
        frame the pointer is invalid; return the last good position instead of
        reading from a bogus address (#66).
        """
        ptr = self.client.read32(Addr.PLAYER_PTR)
        if not self._valid_ewram_ptr(ptr):
            return self._last_pos
        self._last_pos = (self.client.read16(ptr), self.client.read16(ptr + 2))
        return self._last_pos

    def read_warp_slot(self, offset: int) -> tuple[tuple[int, int], tuple[int, int]] | None:
        """((bank, id), (x, y)) of a saved warp in SaveBlock1 (Addr.ESCAPE_WARP_OFFSET / LAST_HEAL_WARP_OFFSET), or None when it is not set or not readable."""
        ptr = self.client.read32(Addr.PLAYER_PTR)
        if not self._valid_ewram_ptr(ptr):
            return None
        mp = (self.client.read8(ptr + offset), self.client.read8(ptr + offset + 1))
        x, y = self.client.read16(ptr + offset + 4), self.client.read16(ptr + offset + 6)
        if mp == (0, 0) or x > 0x7FFF or y > 0x7FFF:          # zeroed, or the -1 "no position" values
            return None
        return mp, (x, y)

    def read_current_map(self) -> tuple[int, int]:
        """Current (map_bank, map_id) from the live DMA map block.

        NOT the absolute Addr.MAP_BANK/MAP_ID — those are the parent OUTDOOR map
        and stay on the town while you are inside its buildings, so they report
        e.g. Pallet Town (3,0) even in the player's bedroom. The block behind
        PLAYER_PTR carries the true current map at +0x04 (group) / +0x05 (num),
        which is what MAP_NAMES is keyed on. Returns the last good map when the
        pointer is invalid (title/reset/transition) rather than a bogus (#66).
        """
        ptr = self.client.read32(Addr.PLAYER_PTR)
        if not self._valid_ewram_ptr(ptr):
            return self._last_map
        now = (self.client.read8(ptr + Addr.MAP_GROUP_OFFSET), self.client.read8(ptr + Addr.MAP_NUM_OFFSET))
        if now != self._last_map and not hasattr(self.client, "map_loads"):
            self._epoch_extra = getattr(self, "_epoch_extra", 0) + 1              # no emulator-side count (a fake client): fall back to the map changes we have seen
        self._last_map = now
        return self._last_map

    def read_state(self) -> GameState:
        context = self.detect_context()
        party   = self.read_party()
        px, py  = self.read_player_pos()
        map_bank, map_id = self.read_current_map()
        badge_count, badge_bits = self.read_badges()
        return GameState(
            context=context,
            badges=badge_count,
            badge_bits=badge_bits,
            party=party,
            party_count=len(party),
            map_bank=map_bank,
            map_id=map_id,
            player_x=px,
            player_y=py,
            screen_fading=(context == GameContext.TRANSITIONING),
        )

    def diff(self, before: GameState | None, after: GameState) -> StateDiff:
        d = StateDiff()
        if before is None:
            return d
        d.badges_changed     = before.badges != after.badges
        d.party_size_changed = before.party_count != after.party_count
        d.battle_started     = (before.context != GameContext.IN_BATTLE and
                                after.context  == GameContext.IN_BATTLE)
        d.battle_ended       = (before.context == GameContext.IN_BATTLE and
                                after.context  != GameContext.IN_BATTLE)
        d.context_changed    = before.context != after.context

        # Pair each mon with ITSELF, not with whatever now sits in the same slot: a switch (and the
        # battle party screen's physical reorder) permutes gPlayerParty, which read as "Slot 0
        # leveled up 18→5; Slot 1 leveled up 5→18" and fed the model nonsense. Prefer the same slot
        # when it is the same species, else the first unclaimed earlier mon of that species.
        claimed: set[int] = set()
        pairs: list[tuple[int, int]] = []
        by_pid = {bq.personality: k for k, bq in enumerate(before.party) if bq.personality}
        for i, a in enumerate(after.party):
            j = None
            if a.personality and by_pid:
                j = by_pid.get(a.personality)      # the same Pokémon (survives reorders AND evolution); new mons stay unpaired
                if j is not None and j in claimed:
                    j = None
                if j is not None:
                    claimed.add(j)
                    pairs.append((j, i))
                continue
            if i < len(before.party) and before.party[i].species_id == a.species_id and i not in claimed:
                j = i
            else:
                j = next((k for k, bq in enumerate(before.party)
                          if k not in claimed and bq.species_id == a.species_id), None)
            if j is None and i < len(before.party) and i not in claimed:
                j = i                      # unknown species (decryption gave 0): fall back to the slot
            if j is not None:
                claimed.add(j)
                pairs.append((j, i))
        for j, i in pairs:
            b, a = before.party[j], after.party[i]
            who = f"{a.species_name or 'Pokémon'} (slot {i + 1})"      # counted from 1, as switch_pokemon and every other tool count
            if b.current_hp != a.current_hp:
                d.hp_changed.append(i)
                if a.current_hp < b.current_hp:
                    d.notes.append(f"{who} took damage: {b.current_hp}→{a.current_hp} HP")
                else:
                    d.notes.append(f"{who} healed: {b.current_hp}→{a.current_hp} HP")
            if b.level != a.level:
                d.level_changed.append(i)
                d.notes.append(f"{who} leveled up: {b.level}→{a.level}")
            if b.move_ids != a.move_ids:
                d.moves_changed.append(i)
                d.notes.append(f"{who} learned a new move")
        if d.badges_changed:
            d.notes.append(f"Badge count: {before.badges}→{after.badges}")
        return d
