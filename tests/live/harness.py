"""Helpers for staging live scenarios (party patching, forcing a wild battle, ...)."""
import pytest

from game.constants import Addr
from game.memory_reader import SUBSTRUCT_ORDER
from game.state import GameContext

B1 = Addr.BATTLE_MON0_SPECIES + 0x58          # gBattleMons[1]: the live foe


class Live:
    def __init__(self, rt, live_dir):
        self.rt, self.dir = rt, live_dir
        self.c, self.r, self.m = rt.client, rt.reader, rt.mgba
        self.m.unrestricted_writes = True               # fixtures stage memory on purpose; the agent itself never does (game/write_guard.py)

    def load(self, name: str) -> None:
        path = self.dir / f"{name}.ss1"
        if not path.exists():
            pytest.skip(f"fixture {path} missing — see tests/live/README.md")
        assert self.m.load_state_file(str(path)), f"could not load {path}"
        self.m.tick(30)
        self.heal_hp()
        # Hermetic per test (#279): the runtime is shared by the whole session, so skill state and long-term memory from an earlier test leaked into later ones (a "Brock beaten" entry in
        # ltm sent quest('brock') on to Misty's gym; a once-only warning already given hid the next test's first reply). Reset every declared field to its class default.
        from agent.skills.state import SkillState
        for attr in [n for n in list(vars(self.c)) if hasattr(SkillState, n)]:
            delattr(self.c, attr)
        for name in [n for n, v in list(vars(self.c).items()) if callable(v) and hasattr(type(self.c), n)]:
            delattr(self.c, name)                        # a test's instance-level stand-in for a method (c._go_to = lambda…, c._vr_warp = …) must not outlive it
        self.c.__dict__.pop("_use_move", None)           # a test's one-hit-foe wrapper must not leak into the next test (it cleared the whole League for a later one)
        import copy
        from memory.long_term import DEFAULTS
        self.rt.ltm.data = copy.deepcopy(DEFAULTS)

    def give_item(self, item_id: int, qty: int = 1) -> None:
        """Put `qty` of `item_id` in the first free Items-pocket slot (quantities are XOR'd with the save key)."""
        sb1 = self.m.read32(Addr.SAVEBLOCK1_PTR)
        k16 = self.r._encryption_key() & 0xFFFF
        for i in range(Addr.ITEMS_SLOTS):
            base = sb1 + Addr.ITEMS_OFFSET + 4 * i
            if self.m.read16(base) == 0:
                self.m.write16(base, item_id)
                self.m.write16(base + 2, qty ^ k16)
                return
        raise AssertionError("Items pocket is full")

    def nicknames_of(self, species_id: int) -> list[str]:
        """The names of every Pokémon of `species_id` in the party and the PC: a gift that was not nicknamed carries the species name."""
        return ([p.nickname for p in self.r.read_party() if p.species_id == species_id]
                + [b["nickname"] for b in self.r.read_boxes() if b["species_id"] == species_id])

    def give_balls(self, item_id: int = 2, qty: int = 30) -> None:
        """Set the Balls pocket's first slot to `qty` of `item_id` (Ultra Balls by default): quest('zapdos') & co. ask for a stock first."""
        base = self.m.read32(Addr.SAVEBLOCK1_PTR) + Addr.BALLS_OFFSET
        self.m.write16(base, item_id)
        self.m.write16(base + 2, qty ^ (self.r._encryption_key() & 0xFFFF))

    def give_key_item(self, item_id: int) -> None:
        """Put a key item (Silph Scope, Poké Flute, Secret Key, …) in the first free Key Items slot. Quantities are XOR'd like the Items pocket."""
        sb1 = self.m.read32(Addr.SAVEBLOCK1_PTR)
        k16 = self.r._encryption_key() & 0xFFFF
        for i in range(Addr.KEY_ITEMS_SLOTS):
            base = sb1 + Addr.KEY_ITEMS_OFFSET + 4 * i
            if self.m.read16(base) == item_id:
                return
            if self.m.read16(base) == 0:
                self.m.write16(base, item_id)
                self.m.write16(base + 2, 1 ^ k16)
                return
        raise AssertionError("Key Items pocket is full")

    def fly_to(self, town: str, badges: int = 0b1111111, flags=(), key_items=()) -> None:
        """Stage: give the lead Fly, the badges, the visited flag of `town` (and any extra flags / key items), then fly there."""
        import json
        from agent.skills.hm import FLY_SPOTS
        self.patch_mon(0, moves=[33, 19, 0, 0], pps=[35, 15, 0, 0])
        self.set_badges(badges)
        self.set_flag(FLY_SPOTS[town.lower()][2])
        for f in flags:
            self.set_flag(f)
        for k in key_items:
            self.give_key_item(k)
        out = self.c._execute("fly_to", json.dumps({"town": town.split()[0]}))
        assert tuple(self.r.read_current_map()) == FLY_SPOTS[town.lower()][0], out
        self.patch_mon(0, moves=[75, 22, 33, 0], pps=[25, 25, 35, 0])        # back to real attacks (Razor Leaf / Vine Whip / Tackle)
        self.heal_hp()

    def warp_to(self, dest: tuple, x: int | None = None, y: int | None = None) -> None:
        """Stage: put the player on map `dest` = (bank, id) at tile (x, y) — by writing SaveBlock1's position and current map and handing gMain.callback2 to the game's own map loader (the
        run a door or stairs starts), so objects, the tileset and the camera are loaded for real; works from any map, indoors included (Fly does not). Without (x, y) the player lands on the
        map's entrance: the first warp that leads outdoors (bank 3), else its first warp tile. Ends on the free field."""
        from knowledge.map_graph import MAP_WARPS
        dest = tuple(dest)
        if x is None or y is None:
            warps = MAP_WARPS.get(dest) or []
            assert warps, f"no warps known for map {dest}: pass x and y"
            x, y, _ = next((w for w in warps if w[2][0] == 3), warps[0])
        sb1 = self.m.read32(Addr.SAVEBLOCK1_PTR)
        self.m.write16(sb1 + 0, x)                                         # pos.x / pos.y
        self.m.write16(sb1 + 2, y)
        self.m.write8(sb1 + 4, dest[0])                                    # location: mapGroup, mapNum, warpId (-1: not a warp), x, y
        self.m.write8(sb1 + 5, dest[1])
        self.m.write8(sb1 + 6, 0xFF)
        self.m.write16(sb1 + 8, x)
        self.m.write16(sb1 + 10, y)
        self.m.write32(Addr.GMAIN_CALLBACK2, Addr.CB2_MAP_LOAD)
        for _ in range(40):
            self.m.tick(20)
            if self.m.read32(Addr.GMAIN_CALLBACK2) == Addr.CB2_OVERWORLD and self.r.detect_context() == GameContext.OVERWORLD:
                break
        self.m.tick(30)
        assert (tuple(self.r.read_current_map()), tuple(self.r.read_player_pos())) == (dest, (x, y)), (self.r.read_current_map(), self.r.read_player_pos(), self.r.detect_context())

    def defeat_all_trainers(self) -> None:
        """Stage: mark every trainer (flags 0x500..0x7E6) as already beaten — for tests about NAVIGATION, where a fight on the way is noise
        (a defeated trainer just repeats his post-battle line; line-of-sight trainers no longer start fights)."""
        sb1 = self.m.read32(Addr.SAVEBLOCK1_PTR)
        for n in range(0x500, 0x7E7):
            a = sb1 + Addr.FLAGS_OFFSET + (n >> 3)
            self.m.write8(a, self.m.read8(a) | (1 << (n & 7)))

    def set_dex(self, caught: int, seen: int | None = None) -> None:
        """Stage: make the Pokédex hold species 1..`caught` as CAUGHT and 1..`seen` (default: the same) as seen. The game counts a species as caught only when its
        owned bit AND all three seen arrays agree (SaveBlock2 owned + seen, SaveBlock1 seen1 + seen2), so all four are written."""
        seen = caught if seen is None else max(seen, caught)
        sb1, sb2 = self.m.read32(Addr.SAVEBLOCK1_PTR), self.m.read32(Addr.SAVEBLOCK2_PTR)

        def fill(base, n):
            for i in range(52):
                bits = sum(1 << b for b in range(8) if i * 8 + b < n)
                self.m.write8(base + i, bits)
        fill(sb2 + Addr.DEX_OWNED_OFFSET, caught)
        for base in (sb2 + Addr.DEX_SEEN_OFFSET, sb1 + 0x5F8, sb1 + 0x3A18):
            fill(base, seen)

    def set_money(self, yen: int) -> None:
        sb1 = self.m.read32(Addr.SAVEBLOCK1_PTR)
        self.m.write32(sb1 + Addr.MONEY_OFFSET, yen ^ self.r._encryption_key())

    def set_coins(self, n: int) -> None:
        sb1 = self.m.read32(Addr.SAVEBLOCK1_PTR)
        self.m.write16(sb1 + Addr.COINS_OFFSET, n ^ (self.r._encryption_key() & 0xFFFF))

    def repel(self, steps: int = 250) -> None:
        """Stage: VAR_REPEL_STEP_COUNT — wild Pokémon weaker than the lead stay away for `steps` steps, so a test about walking a dungeon is not decided by its encounter rate."""
        sb1 = self.m.read32(Addr.SAVEBLOCK1_PTR)
        self.m.write16(sb1 + Addr.VARS_OFFSET + 2 * (0x4020 - 0x4000), steps)

    def set_flag(self, n: int, on: bool = True) -> None:
        sb1 = self.m.read32(Addr.SAVEBLOCK1_PTR)
        a = sb1 + Addr.FLAGS_OFFSET + (n >> 3)
        v = self.m.read8(a)
        self.m.write8(a, (v | (1 << (n & 7))) if on else (v & ~(1 << (n & 7))))

    def set_var(self, n: int, value: int) -> None:
        """Stage: a script variable (VAR_*, 0x4000+): SaveBlock1 vars at +0x1000, 2 bytes each."""
        sb1 = self.m.read32(Addr.SAVEBLOCK1_PTR)
        self.m.write16(sb1 + Addr.VARS_OFFSET + 2 * (n - 0x4000), value)

    def national_dex(self) -> None:
        """What the game's EnableNationalPokedex writes: the flag, the var and the Pokédex's magic byte (the game checks all three)."""
        self.set_flag(0x840)
        self.set_var(0x404E, 0x6258)
        self.m.write8(self.m.read32(Addr.SAVEBLOCK2_PTR) + 0x18 + 3, 0xB9)            # gSaveBlock2Ptr->pokedex.nationalMagic

    def set_badges(self, mask: int) -> None:
        sb1 = self.m.read32(Addr.SAVEBLOCK1_PTR)
        self.m.write8(sb1 + Addr.BADGES_OFFSET, mask)

    def heal_hp(self) -> None:
        for i in range(len(self.r.read_party())):
            b = Addr.PARTY_DATA + 100 * i
            self.m.write16(b + 0x56, self.m.read16(b + 0x58))

    def fight_on(self) -> None:
        """Play the open battle to its end. The autopilot hands it back when Sand Attack / Smokescreen has ruined our accuracy (a model would switch out, which resets it): reset the
        stage and go on, so whether a test about a quest passes does not hang on which wild Pokémon happened to turn up."""
        for _ in range(6):
            self.c._auto_fight()
            if self.r.detect_context() != GameContext.IN_BATTLE:
                return
            self.m.write8(Addr.BATTLE_MON0_SPECIES + 0x18 + 6, 6)          # gBattleMons[0].statStages[STAT_ACC], 6 = unchanged

    def patch_mon(self, slot, moves=None, pps=None, level=None, exp=None, species=None, fateful=None, item=None) -> None:
        """Rewrite a party member's moves / PP / level / exp / species / fateful-encounter bit / held item in the encrypted struct (and its checksum).
        Keep exp consistent with level, or the game hangs on the 'gained EXP' text."""
        m = self.m
        b = Addr.PARTY_DATA + 100 * slot
        raw = bytearray(m.read8(b + i) for i in range(100))
        pid = int.from_bytes(raw[0:4], "little")
        key = pid ^ int.from_bytes(raw[4:8], "little")
        enc = bytearray(raw[32:80])
        for i in range(0, 48, 4):
            enc[i:i + 4] = (int.from_bytes(enc[i:i + 4], "little") ^ key).to_bytes(4, "little")
        order = SUBSTRUCT_ORDER[pid % 24]
        ai, gi = order.index("A") * 12, order.index("G") * 12
        if species is not None:
            enc[gi:gi + 2] = species.to_bytes(2, "little")
        if item is not None:
            enc[gi + 2:gi + 4] = item.to_bytes(2, "little")
        if exp is not None:
            enc[gi + 4:gi + 8] = exp.to_bytes(4, "little")
        for i, mv in enumerate(moves or []):
            enc[ai + i * 2:ai + i * 2 + 2] = mv.to_bytes(2, "little")
        for i, pp in enumerate(pps or []):
            enc[ai + 8 + i] = pp
        if fateful is not None:
            mi = order.index("M") * 12
            enc[mi + 11] = (enc[mi + 11] & 0x7F) | (0x80 if fateful else 0)          # modernFatefulEncounter: bit 31 of the ribbons word
        chk = sum(int.from_bytes(enc[i:i + 2], "little") for i in range(0, 48, 2)) & 0xFFFF
        out = bytearray(enc)
        for i in range(0, 48, 4):
            out[i:i + 4] = (int.from_bytes(out[i:i + 4], "little") ^ key).to_bytes(4, "little")
        for i in range(48):
            m.write8(b + 32 + i, out[i])
        m.write8(b + 28, chk & 0xFF)
        m.write8(b + 29, chk >> 8)
        if level:
            m.write8(b + 0x54, level)

    def add_mon(self, species: int, level: int, moves=(33, 0, 0, 0), pps=None) -> int:
        """Stage: append a party member (a copy of slot 0's struct, re-typed): `species` at `level` with a growth-consistent exp total and `moves` (full PP). Returns its slot."""
        from knowledge.growth import exp_for_level
        from knowledge.growth_data import GROWTH_RATE
        n = self.m.read8(Addr.PARTY_COUNT)
        assert 1 <= n < 6, f"party of {n}: nothing to copy from, or full"
        for i in range(100):
            self.m.write8(Addr.PARTY_DATA + 100 * n + i, self.m.read8(Addr.PARTY_DATA + i))
        self.patch_mon(n, moves=list(moves), pps=list(pps) if pps is not None else [35 if mv else 0 for mv in moves], level=level, exp=exp_for_level(GROWTH_RATE.get(species, 0), level), species=species)
        self.m.write8(Addr.PARTY_COUNT, n + 1)
        self.heal_hp()
        return n

    def strong_lead(self, level: int = 60, exp: int = 211060) -> None:
        """Stage: make the lead (the fixture's Venusaur, Medium-Slow growth) a level-60 with a consistent exp total, so a long dungeon of L40+ wild
        Pokémon cannot out-level it — and, because it stays well under L61, no level-up recomputes the stats that boost_party() raised."""
        self.patch_mon(0, level=level, exp=exp)
        self.boost_party()

    def league_ready(self, level: int = 58) -> None:
        """Stage: every party member at `level` with an exp total consistent with its growth rate — a team past quest('elite_four')'s level wall (L54 best, five at L46+)."""
        from knowledge.growth import exp_for_level
        from knowledge.growth_data import GROWTH_RATE
        for slot, mon in enumerate(self.r.read_party()):
            self.patch_mon(slot, level=level, exp=exp_for_level(GROWTH_RATE.get(mon.species_id, 0), level))
        self.boost_party()

    def add_twin(self) -> int:
        """Stage: append an exact copy of slot 0 that is a DIFFERENT Pokémon (its own personality value; +24 keeps the substruct order). Returns its slot."""
        n = self.m.read8(Addr.PARTY_COUNT)
        assert 1 <= n < 6
        src, dst = Addr.PARTY_DATA, Addr.PARTY_DATA + 100 * n
        for i in range(100):
            self.m.write8(dst + i, self.m.read8(src + i))
        self.set_personality(n, self.m.read32(src) + 24)
        self.m.write8(Addr.PARTY_COUNT, n + 1)
        self.heal_hp()
        return n

    def set_personality(self, slot: int, value: int) -> None:
        """Stage: give party member `slot` the personality `value`, re-keying its encrypted struct. `value` must differ from the current one by a multiple of 24 (the substruct order)."""
        b = Addr.PARTY_DATA + 100 * slot
        old, new = self.m.read32(b), value & 0xFFFFFFFF
        assert old % 24 == new % 24, (old, new)
        for i in range(4):
            self.m.write8(b + i, (new >> (8 * i)) & 0xFF)
        for i in range(48):                                                        # the struct is XORed with personality ^ OT id
            self.m.write8(b + 32 + i, self.m.read8(b + 32 + i) ^ (((old ^ new) >> (8 * (i % 4))) & 0xFF))

    def set_nickname(self, slot: int, name: str) -> None:
        """Stage: write party member `slot`'s nickname (up to 10 characters of the game's text)."""
        from game.constants import GEN3_CHARSET
        code = {ch: byte for byte, ch in GEN3_CHARSET.items() if ch and len(ch) == 1}
        raw = [code[ch] for ch in name[:10]] + [0xFF] * (10 - len(name[:10]))
        for i, byte in enumerate(raw):
            self.m.write8(Addr.PARTY_DATA + 100 * slot + 8 + i, byte)

    def real_stats(self) -> None:
        """Stage: give every party member the battle stats the game would compute for its species, level, IVs, EVs and nature, and full HP. For a team that must play like a real one:
        boost_party's 400 HP / 220 stats are undone by the first level-up."""
        from knowledge.base_stats import BASE_STATS
        for slot, mon in enumerate(self.r.read_party()):
            base = BASE_STATS[mon.species_id][0]                                    # (HP, Atk, Def, Spe, SpA, SpD), the party struct's order too
            core = [(2 * base[k] + mon.ivs[k] + mon.evs[k] // 4) * mon.level // 100 for k in range(6)]
            up, down = divmod(mon.personality % 25, 5)                              # nature: +10% / -10% on one of Atk..SpD (equal = neutral)
            hp = core[0] + mon.level + 10
            stats = [(core[k] + 5) * (100 + 10 * ((k - 1 == up) - (k - 1 == down))) // 100 for k in range(1, 6)]
            for off, value in zip((0x56, 0x58, 0x5A, 0x5C, 0x5E, 0x60, 0x62), [hp, hp, *stats]):
                self.m.write16(Addr.PARTY_DATA + 100 * slot + off, value)

    def boost_party(self, hp: int | None = 400, stat: int = 220) -> None:
        """Stage: raise every party member's stored battle stats (HP, Atk, Def, Spe, SpA, SpD) and refill HP, so a test about a long dungeon is not
        decided by a fixture party that is 10-20 levels under the trainers (the level and exp are left alone: the exp text stays consistent). `hp` None: the
        real maximum. Use that where low levels fight on: a level-up takes a staged maximum back (400 -> 49) off the HP that is left, and below zero the HP bar never ends."""
        for slot in range(len(self.r.read_party())):
            b = Addr.PARTY_DATA + 100 * slot
            for off in (0x56, 0x58):
                self.m.write16(b + off, hp or self.m.read16(b + 0x58))
            for off in (0x5A, 0x5C, 0x5E, 0x60, 0x62):
                self.m.write16(b + off, stat)

    def wild_battle(self, tries: int = 600) -> bool:
        """Stand on grass and wander until a wild battle starts."""
        if not self.c._relocate_to_grass():
            return False
        st = {"stuck": 0, "reloc": 0}
        for _ in range(tries):
            if self.r.detect_context() == GameContext.IN_BATTLE:
                return True
            self.c._grass_step(st, "x")
        return False

    def set_foe_hp(self, hp: int) -> None:
        self.m.write16(B1 + 0x28, hp)

    def read_exp(self, slot: int) -> int:
        """Experience points of party member `slot` (decrypts the Growth substruct)."""
        m = self.m
        b = Addr.PARTY_DATA + 100 * slot
        raw = bytearray(m.read8(b + i) for i in range(100))
        pid = int.from_bytes(raw[0:4], "little")
        key = pid ^ int.from_bytes(raw[4:8], "little")
        enc = bytearray(raw[32:80])
        for i in range(0, 48, 4):
            enc[i:i + 4] = (int.from_bytes(enc[i:i + 4], "little") ^ key).to_bytes(4, "little")
        gi = SUBSTRUCT_ORDER[pid % 24].index("G") * 12
        return int.from_bytes(enc[gi + 4:gi + 8], "little")
