"""What a battle tool reports is what happened: the escape that failed, our own faint, the HP once the turn is really over, and which of two twins is fighting."""
import json

from game.constants import Addr
from game.menu import forced_party_screen
from game.state import GameContext
from live.harness import B1

B0 = Addr.BATTLE_MON0_SPECIES


def _wild(live, hp=60, stat=40):
    live.load("threemon")
    live.boost_party(hp=hp, stat=stat)
    assert live.wild_battle()
    live.c._advance_dialog()
    for _ in range(60):                                           # the opening text may still be up
        if live.m.read32(Addr.BATTLE_MAIN_FUNC) == Addr.BATTLE_MAIN_ACTION_SELECT:
            return
        live.c._battle_advance()
        live.m.tick(20)
    raise AssertionError("the battle never asked for a turn")


def _foe_attacks(live, attack=900, speed=900):
    """The foe only knows Tackle, hits this hard and moves first."""
    live.m.write16(B1 + 2, attack)
    live.m.write16(B1 + 6, speed)
    for i in range(4):
        live.m.write16(B1 + 0x0C + 2 * i, 33)


def _ours_at(live, hp):
    live.m.write16(B0 + 0x28, hp)
    live.m.write16(Addr.PARTY_DATA + 0x56, hp)


def _tough_foe(live, hp=500):
    live.m.write16(B1 + 0x2C, hp)
    live.set_foe_hp(hp)


def _hps(live):
    return live.r.read_active_battle_hp(), live.r.read_enemy_lead().current_hp


def test_a_failed_escape_that_costs_our_pokemon_is_not_reported_as_an_escape(live, tmp_path):
    """flee_battle said "Got away safely" whenever the battle screen was gone, and the replacement screen a faint forces open is not the battle screen."""
    _wild(live)
    state = str(tmp_path / "flee.ss1")
    assert live.m.save_state_file(state)
    failed = 0
    for k in range(12):                                           # the escape roll depends on the frame: try a few
        assert live.m.load_state_file(state)
        live.m.tick(5 + 7 * k)
        _foe_attacks(live)
        _ours_at(live, 1)
        live.m.write16(B0 + 6, 1)                                 # far slower than the foe: the escape can fail
        out = live.c._flee_battle()
        if forced_party_screen(live.m, live.r):
            failed += 1
            assert "Got away" not in out and "did NOT escape" in out and "switch_pokemon" in out, out
            sent = live.c._execute("switch_pokemon", json.dumps({"target": "2"}))         # and the way out it names works
            assert "Switched in" in sent, sent
            break
        assert "Got away" in out and live.r.detect_context() != GameContext.IN_BATTLE, out
    assert failed, "no escape failed in 12 tries: the scene is not set"


def test_use_move_after_our_own_faint_asks_for_the_replacement(live):
    """The foe's reply knocks our Pokémon out: the result said "yours 0/27 … Still in battle — call use_move again"."""
    _wild(live)
    _tough_foe(live)
    _foe_attacks(live, speed=1)                                 # our move lands first, then the reply
    _ours_at(live, 1)
    out = live.c._execute("use_move", json.dumps({"move": next(m for m in live.r.read_active_battle_moves()[1] if m)}))
    assert live.r.read_active_battle_hp() == 0 and forced_party_screen(live.m, live.r), out
    assert "use_move again" not in out and "fainted" in out and "switch_pokemon" in out, out


def test_the_hp_after_a_long_turn_is_the_hp_the_next_turn_starts_with(live):
    """Leech Seed drains at the END of the turn, past the old 1,500-frame cap: the foe's HP was reported from the middle of it."""
    _wild(live, hp=300)
    _tough_foe(live)
    _foe_attacks(live, attack=20, speed=1)
    names = [m for m in live.r.read_active_battle_moves()[1] if m]
    assert "Leech Seed" in names and "Growl" in names, names
    for move in ("Leech Seed", "Growl", "Growl"):
        out = live.c._use_move(move)
        mine, foe = _hps(live)
        assert live.m.read32(Addr.BATTLE_MAIN_FUNC) == Addr.BATTLE_MAIN_ACTION_SELECT, out
        live.m.tick(600)
        assert _hps(live) == (mine, foe), out                     # nothing was still to come
        assert f"{foe}/500" in out and f"yours {mine}/" in out, out


def test_use_item_reports_the_hp_after_the_foes_reply(live):
    """An item costs the turn, and use_item returned before the foe used it: 27/27 reported, 25/27 a moment later."""
    _wild(live)
    live.give_item(13, 3)
    _tough_foe(live)
    _foe_attacks(live, attack=60)
    _ours_at(live, 30)
    out = live.c._execute("use_item", json.dumps({"item": "Potion"}))
    mine, _foe = _hps(live)
    assert "healed +20 HP (50/" in out and f"yours {mine}/" in out, out
    assert live.m.read32(Addr.BATTLE_MAIN_FUNC) == Addr.BATTLE_MAIN_ACTION_SELECT, out
    live.m.tick(600)
    assert live.r.read_active_battle_hp() == mine, out


def test_a_twin_can_be_switched_in_and_the_right_one_reads_as_active(live):
    """Two Pokémon of one species: the switch was refused ("already the one battling"), and the observation marked both as ACTIVE."""
    from game.memory_reader import active_slot
    from knowledge.matchup import roster
    live.load("threemon")
    twin = live.add_twin()
    assert live.wild_battle()
    live.c._advance_dialog()
    party = live.r.read_party()
    assert party[0].species_id == party[twin].species_id and party[0].personality != party[twin].personality
    assert active_slot(live.r, party) == 0
    _foe_attacks(live, attack=5)
    out = live.c._execute("switch_pokemon", json.dumps({"target": str(twin + 1)}))
    assert "Switched in" in out, out
    assert live.r.read_active_battle_personality() == party[twin].personality, out
    now = live.r.read_party()
    at = active_slot(live.r, now)
    assert now[at].personality == party[twin].personality
    assert roster(now, now[at].species_id, foe_name="PIDGEY", foe_level=5, active_i=at).count("ACTIVE") == 1
    again = live.c._execute("switch_pokemon", json.dumps({"target": str(at + 1)}))
    assert "already the one battling" in again, again
