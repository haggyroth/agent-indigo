"""A Pokémon read while the game itself was using it: its data block is plain, or half converted (DecryptBoxMon / EncryptBoxMon work in place)."""
import pytest

from conftest import FakeClient, build_party_mon
from game.constants import Addr, SPECIES_NAMES
from game.memory_reader import LeafGreenReader, checksum_ok, settled

PID, OT = 0x9A3C51E7, 0x4B1D0C22
NIDORAN_F = 29


def _mon(species=NIDORAN_F, **kw):
    kw = {"level": 24, "cur_hp": 40, "max_hp": 55, **kw}
    return build_party_mon(PID, OT, species=species, **kw)


def _caught(k: int, half: int = 0) -> bytes:
    """`_mon()` with its first k words already plain and, with `half`, word k with one XOR (by `half`) done."""
    raw = bytearray(_mon())
    for i in range(12):
        key = PID ^ OT if i < k else half if i == k else 0
        w = int.from_bytes(raw[32 + 4 * i:36 + 4 * i], "little") ^ key
        raw[32 + 4 * i:36 + 4 * i] = w.to_bytes(4, "little")
    return bytes(raw)


@pytest.mark.parametrize("half", [0, PID, OT])
@pytest.mark.parametrize("k", range(13))
def test_every_half_way_state_is_put_back(k, half):
    raw = _caught(k, half)
    assert (raw if checksum_ok(raw) else settled(raw)) == _mon()


def test_encrypting_again_is_recognised_too():
    raw = bytearray(_caught(12))
    for i in range(5):                                                       # the first five words are encrypted once more
        w = int.from_bytes(raw[32 + 4 * i:36 + 4 * i], "little") ^ PID ^ OT
        raw[32 + 4 * i:36 + 4 * i] = w.to_bytes(4, "little")
    assert settled(bytes(raw)) == _mon()


def test_noise_is_not_talked_into_a_pokemon():
    bad = bytearray(_mon())
    bad[40:60] = bytes(range(20))
    assert settled(bytes(bad)) is None and settled(b"short") is None


def _reader(raw):
    fc = FakeClient()
    r = LeafGreenReader(fc)
    fc.set32(Addr.GMAIN_CALLBACK2, Addr.CB2_BATTLE)
    r.read_active_battle_species = lambda: 0

    def put(b):
        for i, v in enumerate(b):
            fc.set8(Addr.ENEMY_PARTY + i, v)
    put(raw)
    return r, put


def test_the_wild_foe_keeps_its_name_whatever_the_moment():
    for k in range(13):
        foe = _reader(_caught(k))[0].read_enemy_lead()
        assert (foe.species_id, foe.species_name, foe.level, foe.valid) == (NIDORAN_F, SPECIES_NAMES[NIDORAN_F], 24, True), k


def test_an_unreadable_foe_is_the_last_good_one_with_the_hp_of_now_and_never_a_number():
    broken = bytearray(_mon(cur_hp=7))
    broken[40:60] = bytes(range(60, 80))
    r, put = _reader(_mon())
    assert r.read_enemy_lead().current_hp == 40
    put(broken)
    foe = r.read_enemy_lead()
    assert (foe.species_name, foe.current_hp, foe.stale) == (SPECIES_NAMES[NIDORAN_F], 7, True)
    fresh = _reader(broken)[0].read_enemy_lead()                              # nothing good was ever read
    assert "#" not in fresh.species_name


def test_every_pokemon_that_can_be_met_has_a_name():
    from knowledge.wild_locations import WILD_LOCATIONS
    assert len(WILD_LOCATIONS) > 50 and [n for n in {*range(1, 252), *WILD_LOCATIONS} if not SPECIES_NAMES.get(n)] == []
