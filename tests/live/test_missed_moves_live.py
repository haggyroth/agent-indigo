"""use_move tells a miss from a hit on the real game: the foe\x27s evasion is held at +6 (Koga\x27s Muk in run 20261223-004824), so an ordinary attack lands about one time in three."""
from game.state import GameContext
from live.harness import B1

EVASION = B1 + 0x19 + 6                                          # gBattleMons[1].statStages[STAT_EVASION]; 6 = unchanged, 12 = +6


def test_a_miss_is_reported_and_a_hit_is_not(live):
    live.load("threemon")
    live.patch_mon(0, moves=[33, 129, 0, 0], pps=[35, 20, 0, 0])     # Tackle, Swift
    live.boost_party()                                               # nobody faints: the test is about the wording
    assert live.wild_battle()
    live.c._advance_dialog()
    seen = {"hit": 0, "miss": 0}
    for _ in range(25):
        assert live.r.detect_context() == GameContext.IN_BATTLE
        live.m.write8(EVASION, 12)
        live.m.write16(B1 + 0x2C, 500)                               # a foe that outlasts the test
        live.set_foe_hp(400)
        out = live.c._use_move("Tackle")
        missed = live.r.read_enemy_lead().current_hp == 400
        assert ("NO damage" in out) == missed, out
        if missed:
            assert "to hit" in out and "Never misses: Swift (yours)" in out, out
        seen["miss" if missed else "hit"] += 1
        if min(seen.values()) >= 2:
            break
    assert min(seen.values()) >= 1, seen
    live.m.write8(EVASION, 12)
    live.set_foe_hp(400)
    assert "NO damage" not in live.c._use_move("Swift") and live.r.read_enemy_lead().current_hp < 400       # skips the roll
