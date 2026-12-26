"""LeafGreenReader against a fake memory — party, badges, context, diff."""
from game.constants import Addr
from game.memory_reader import LeafGreenReader
from game.state import GameContext
from conftest import FakeClient, build_party_mon, stage_overworld


def make_reader(fc: FakeClient) -> LeafGreenReader:
    return LeafGreenReader(fc, decrypt=True)


def test_read_badges_popcount():
    fc = FakeClient()
    sb = 0x02025540
    fc.set32(Addr.SAVEBLOCK1_PTR, sb)
    fc.set8(sb + Addr.BADGES_OFFSET, 0b1011)  # 3 bits set, via the live pointer
    count, bits = make_reader(fc).read_badges()
    assert count == 3
    assert bits == 0b1011


def test_read_badges_ignores_stale_fixed_address():
    # Regression: badges must follow the relocated SaveBlock1, not a fixed addr.
    # A non-zero byte at the old fixed location must NOT be read as a badge.
    fc = FakeClient()
    sb = 0x02025600                       # block relocated away from canonical base
    fc.set32(Addr.SAVEBLOCK1_PTR, sb)
    fc.set8(sb + Addr.BADGES_OFFSET, 0)   # true badges = 0
    fc.set8(0x02026530, 0x04)             # stale garbage at the old fixed address (the removed Addr.BADGES)
    count, bits = make_reader(fc).read_badges()
    assert (count, bits) == (0, 0)


def test_read_badges_returns_last_good_on_invalid_pointer():
    # #66: a title/reset/transition frame reads an invalid SaveBlock1 pointer. We
    # must return the last good badges, not a spurious 0 that would flicker and
    # misfire the badge-increase milestone when it snaps back.
    fc = FakeClient()
    sb = 0x02025540
    fc.set32(Addr.SAVEBLOCK1_PTR, sb)
    fc.set8(sb + Addr.BADGES_OFFSET, 0b11)   # 2 badges
    reader = make_reader(fc)
    assert reader.read_badges() == (2, 0b11)
    fc.set32(Addr.SAVEBLOCK1_PTR, 0)         # pointer goes invalid
    assert reader.read_badges() == (2, 0b11)  # last good, not (0, 0)


def test_read_player_pos_returns_last_good_on_invalid_pointer():
    fc = FakeClient()
    stage_overworld(fc, x=9, y=14)
    reader = make_reader(fc)
    assert reader.read_player_pos() == (9, 14)
    fc.set32(Addr.PLAYER_PTR, 0)             # invalid (mid-transition)
    assert reader.read_player_pos() == (9, 14)


def test_read_current_map_returns_last_good_on_invalid_pointer():
    fc = FakeClient()
    stage_overworld(fc, map_bank=3, map_id=2)
    reader = make_reader(fc)
    assert reader.read_current_map() == (3, 2)
    fc.set32(Addr.PLAYER_PTR, 0x03005008)    # IWRAM, not a valid EWRAM block
    assert reader.read_current_map() == (3, 2)


def test_read_party_skips_empty_slots_and_decodes():
    fc = FakeClient()
    mon0 = build_party_mon(0x1234, 0x9999, level=12, cur_hp=25, max_hp=40,
                           species=1, moves=(33, 0, 0, 0), pp=(35, 0, 0, 0))
    mon1 = build_party_mon(0x5678, 0xAAAA, level=7, cur_hp=0, max_hp=22,
                           species=4, status_word=(1 << 6))  # paralyzed, fainted
    fc.set_bytes(Addr.PARTY_DATA + 0 * 100, mon0)
    fc.set_bytes(Addr.PARTY_DATA + 1 * 100, mon1)
    # slots 2-5 left at level 0 → empty, must be skipped

    party = make_reader(fc).read_party()
    assert len(party) == 2
    assert party[0].level == 12
    assert party[0].current_hp == 25 and party[0].max_hp == 40
    assert party[0].species_id == 1
    assert party[0].move_ids[0] == 33
    assert party[1].level == 7
    assert party[1].is_fainted
    assert party[1].status == "paralyzed"


def test_read_current_map_uses_dma_block_not_stale_parent():
    # Regression: the absolute MAP_BANK/MAP_ID stay on the parent outdoor map
    # (e.g. Pallet Town 3/0) while indoors. read_current_map must report the
    # TRUE current map from the DMA block at [PLAYER_PTR]+0x04/0x05.
    fc = FakeClient()
    stage_overworld(fc)                 # sets both to (3, 0)
    fc.set8(Addr.MAP_BANK, 3)           # parent stays Pallet Town...
    fc.set8(Addr.MAP_ID, 0)
    ptr = fc.read32(Addr.PLAYER_PTR)
    fc.set8(ptr + Addr.MAP_GROUP_OFFSET, 4)   # ...but we're really in the house
    fc.set8(ptr + Addr.MAP_NUM_OFFSET, 2)
    assert make_reader(fc).read_current_map() == (4, 2)
    assert make_reader(fc).read_state().map_bank == 4
    assert make_reader(fc).read_state().map_id == 2


def test_read_enemy_lead_decodes_opponent():
    fc = FakeClient()
    # gEnemyParty[0]: a Pidgey (species 16), L3, 16/16 HP
    fc.set_bytes(Addr.ENEMY_PARTY,
                 build_party_mon(0xABCD, 0x1234, level=3, cur_hp=16, max_hp=16,
                                 species=16, moves=(33, 0, 0, 0), pp=(35, 0, 0, 0)))
    enemy = make_reader(fc).read_enemy_lead()
    assert enemy is not None
    assert enemy.species_id == 16
    assert enemy.level == 3
    assert enemy.current_hp == 16 and enemy.max_hp == 16


def test_read_enemy_lead_none_when_empty():
    fc = FakeClient()  # ENEMY_PARTY slot is level 0 → no battle
    assert make_reader(fc).read_enemy_lead() is None


def _stage_battler(fc, personality, species, level, hp, max_hp):
    """gBattleMons[1], the live foe (struct BattlePokemon: species +0, hp +0x28, level +0x2A, maxHP +0x2C, personality +0x48)."""
    bm = Addr.BATTLE_MON0_SPECIES + 0x58
    fc.set_bytes(bm, species.to_bytes(2, "little"))
    fc.set_bytes(bm + 0x28, hp.to_bytes(2, "little"))
    fc.set8(bm + 0x2A, level)
    fc.set_bytes(bm + 0x2C, max_hp.to_bytes(2, "little"))
    fc.set_bytes(bm + 0x48, personality.to_bytes(4, "little"))


def test_read_enemy_lead_ignores_the_last_battles_foe_while_a_battle_starts():
    fc = FakeClient()
    fc.set_bytes(Addr.ENEMY_PARTY, build_party_mon(0xABCD, 0x1234, level=6, cur_hp=20, max_hp=22, species=72))   # this battle: a Tentacool
    _stage_battler(fc, 0x5555, species=8, level=33, hp=0, max_hp=81)                                             # still the last one: a fainted Wartortle
    enemy = make_reader(fc).read_enemy_lead()
    assert (enemy.species_id, enemy.level, enemy.current_hp, enemy.max_hp) == (72, 6, 20, 22)


def test_read_enemy_lead_follows_the_live_battler_of_this_battle():
    fc = FakeClient()
    fc.set_bytes(Addr.ENEMY_PARTY, build_party_mon(0x1111, 0x1234, level=12, cur_hp=0, max_hp=30, species=74))   # Brock's Geodude, fainted
    fc.set_bytes(Addr.ENEMY_PARTY + 100, build_party_mon(0x2222, 0x1234, level=14, cur_hp=36, max_hp=36, species=95))
    _stage_battler(fc, 0x2222, species=95, level=14, hp=21, max_hp=36)                                           # his Onix is out
    enemy = make_reader(fc).read_enemy_lead()
    assert (enemy.species_id, enemy.level, enemy.current_hp) == (95, 14, 21)


def test_detect_context_overworld():
    fc = FakeClient()
    stage_overworld(fc)
    assert make_reader(fc).detect_context() == GameContext.OVERWORLD


def test_detect_context_transitioning_on_fade():
    fc = FakeClient()
    stage_overworld(fc)
    fc.set8(Addr.FIELD_LOCKED, 0x01)
    assert make_reader(fc).detect_context() == GameContext.TRANSITIONING


def test_detect_context_dialog():
    fc = FakeClient()
    stage_overworld(fc)
    fc.set8(Addr.FIELD_LOCKED, 1)                      # a running script always holds the player still
    fc.set8(Addr.SCRIPT_STATUS, 1)
    assert make_reader(fc).detect_context() == GameContext.DIALOG_OPEN


def test_a_script_status_left_over_from_a_battle_is_not_a_dialogue():
    """Rock Smash's script waits for the encounter it starts, and nothing wakes it afterwards: the status stays 1 while the player walks free."""
    fc = FakeClient()
    stage_overworld(fc)
    fc.set8(Addr.SCRIPT_STATUS, 1)
    assert make_reader(fc).detect_context() == GameContext.OVERWORLD


def test_detect_context_start_menu():
    # An overlay menu is a task of its own on the field callback; the lock alone never means a menu.
    fc = FakeClient()
    stage_overworld(fc)
    fc.set8(Addr.FIELD_LOCKED, 1)
    fc.set32(Addr.TASKS_BASE, Addr.START_MENU_TASK)
    fc.set8(Addr.TASKS_BASE + 4, 1)
    assert make_reader(fc).detect_context() == GameContext.IN_MENU


def test_detect_context_fullscreen_submenu():
    # Bag/Party/etc. swap callback2 to their own handler AND set MENU_OPEN.
    fc = FakeClient()
    fc.set32(Addr.GMAIN_CALLBACK2, 0x08107EB9)  # e.g. the Bag callback
    fc.set8(Addr.MENU_OPEN, 1)
    assert make_reader(fc).detect_context() == GameContext.IN_MENU


def test_stale_menu_flag_after_close_is_overworld():
    # Regression for the phantom-menu trap: after a full-screen menu closes, the
    # game returns to the field callback and unlocks the player, but MENU_OPEN can
    # stay 1 (stale). We must read OVERWORLD, not IN_MENU — otherwise the agent
    # "closes the menu" forever (this killed a real run).
    fc = FakeClient()
    stage_overworld(fc)
    fc.set8(Addr.MENU_OPEN, 1)     # stale leftover
    assert make_reader(fc).detect_context() == GameContext.OVERWORLD


def test_stale_menu_flag_does_not_block_dialog():
    # Same stale MENU_OPEN, but a script/dialog is now running — must read
    # DIALOG_OPEN, not IN_MENU.
    fc = FakeClient()
    stage_overworld(fc)
    fc.set8(Addr.MENU_OPEN, 1)     # stale
    fc.set8(Addr.FIELD_LOCKED, 1)
    fc.set8(Addr.SCRIPT_STATUS, 1)
    assert make_reader(fc).detect_context() == GameContext.DIALOG_OPEN


def test_detect_context_battle():
    fc = FakeClient()
    fc.set32(Addr.GMAIN_CALLBACK2, Addr.CB2_BATTLE)  # battle dispatcher active
    assert make_reader(fc).detect_context() == GameContext.IN_BATTLE


def test_unknown_callback_is_transitioning():
    # Menus, warps, battle intro/outro use other callback2 values → TRANSITIONING.
    fc = FakeClient()
    fc.set32(Addr.GMAIN_CALLBACK2, 0x08000000)  # some other screen callback
    assert make_reader(fc).detect_context() == GameContext.TRANSITIONING


def test_post_battle_overworld_is_overworld():
    # Regression for the old bug: once the battle ends, callback2 returns to the
    # field value, so we must read OVERWORLD even though the old gBattleTypeFlags
    # address would still be non-zero (stale).
    fc = FakeClient()
    stage_overworld(fc)
    fc.set32(0x02022880, 0x04)  # stale leftover — must be ignored now
    assert make_reader(fc).detect_context() == GameContext.OVERWORLD


def test_read_key_item_count():
    fc = FakeClient()
    sb = 0x02025544
    fc.set32(Addr.SAVEBLOCK1_PTR, sb)
    fc.set16(sb + Addr.KEY_ITEMS_OFFSET + 0, 366)  # occupied slot
    fc.set16(sb + Addr.KEY_ITEMS_OFFSET + 4, 361)  # occupied slot (Town Map)
    # remaining slots default to id 0 (empty)
    assert make_reader(fc).read_key_item_count() == 2


def test_key_item_count_zero_when_pointer_invalid():
    fc = FakeClient()
    fc.set32(Addr.SAVEBLOCK1_PTR, 0)  # not a valid EWRAM pointer
    assert make_reader(fc).read_key_item_count() == 0


def test_read_state_and_player_pos():
    fc = FakeClient()
    stage_overworld(fc, x=9, y=14, map_bank=3, map_id=2)
    fc.set_bytes(Addr.PARTY_DATA, build_party_mon(0x1, 0x2, level=5, cur_hp=19, max_hp=19))
    st = make_reader(fc).read_state()
    assert st.context == GameContext.OVERWORLD
    assert st.player_x == 9 and st.player_y == 14
    assert st.map_bank == 3 and st.map_id == 2
    assert st.party_count == 1


def test_diff_detects_damage_level_and_badges():
    fc = FakeClient()
    stage_overworld(fc)
    fc.set_bytes(Addr.PARTY_DATA, build_party_mon(0x1, 0x2, level=5, cur_hp=20, max_hp=20))
    reader = make_reader(fc)
    before = reader.read_state()

    # Take damage + level up + earn a badge (badge via the live SaveBlock1 pointer).
    fc.set_bytes(Addr.PARTY_DATA, build_party_mon(0x1, 0x2, level=6, cur_hp=8, max_hp=22))
    fc.set8(fc.read32(Addr.SAVEBLOCK1_PTR) + Addr.BADGES_OFFSET, 0b1)
    after = reader.read_state()

    d = reader.diff(before, after)
    assert 0 in d.hp_changed
    assert 0 in d.level_changed
    assert d.badges_changed
    assert d.anything_changed


def test_diff_none_before_is_empty():
    fc = FakeClient()
    stage_overworld(fc)
    fc.set_bytes(Addr.PARTY_DATA, build_party_mon(0x1, 0x2, level=5, cur_hp=20, max_hp=20))
    st = make_reader(fc).read_state()
    d = make_reader(fc).diff(None, st)
    assert not d.anything_changed


def test_read_party_exp_reads_each_members_growth_experience():
    fc = FakeClient()
    fc.set8(Addr.PARTY_COUNT, 2)
    fc.set_bytes(Addr.PARTY_DATA + 0 * 100, build_party_mon(0x1234, 0x9999, level=12, cur_hp=25, max_hp=40, species=1, exp=1728))
    fc.set_bytes(Addr.PARTY_DATA + 1 * 100, build_party_mon(0x5678, 0xAAAA, level=7, cur_hp=0, max_hp=22, species=4, exp=343))
    assert make_reader(fc).read_party_exp() == [1728, 343]
    fc.set8(Addr.PARTY_COUNT, 0)
    assert make_reader(fc).read_party_exp() == []
