"""Automatic fighting on the real ROM: with accuracy at its floor the battle is left, untouched, for the model."""
from game.constants import Addr
from game.state import GameContext

ACCURACY_STAGE = Addr.BATTLE_MON0_SPECIES + 0x1E          # gBattleMons[0].statStages[STAT_ACC]; 6 = neutral


def test_auto_fight_leaves_a_battle_it_cannot_aim_in(live):
    live.load("post_hof_played")
    assert live.wild_battle()
    live.c._battle_settle(40)
    foe = Addr.BATTLE_MON0_SPECIES + 0x58
    live.m.write16(foe + 0x2C, 60000)                        # max HP and HP: a foe that outlasts the turn
    live.set_foe_hp(60000)
    live.c._use_move(next(n for n, left in zip(*live.r.read_active_battle_moves()[1:]) if n and left))      # a turn gone by, as Sand Attacks would take
    assert live.r.detect_context() == GameContext.IN_BATTLE and live.c._hand_back_reason() == ""
    live.m.write8(ACCURACY_STAGE, 0)
    assert live.r.read_stat_stages(0)["accuracy"] == -6
    assert live.c._hand_back_reason().startswith("Automatic fighting stopped")
    pp = list(live.r.read_active_battle_moves()[2])
    live.c._auto_fight()
    assert live.r.detect_context() == GameContext.IN_BATTLE and list(live.r.read_active_battle_moves()[2]) == pp
