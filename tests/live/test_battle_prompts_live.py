"""Battle Yes/No boxes and the battle Bag, on the real game."""
import json

import pytest

from game.constants import Addr
from game.state import GameContext
from knowledge.shopping import ITEM_NAMES
from live.test_battle_results_live import _ours_at, _wild

B0 = Addr.BATTLE_MON0_SPECIES


class _Caught(Exception):
    """The nickname box is up and the skill that threw the ball has let go: it is the model's to answer."""


def _caught_and_left_there(live, monkeypatch, tmp_path):
    """Throw balls at a 1-HP foe until one holds, then stop the catch skill at the nickname box, before it presses anything more."""
    _wild(live)
    state = str(tmp_path / "wild.ss1")
    assert live.m.save_state_file(state)
    real = {name: getattr(live.m, name) for name in ("tap", "hold")}

    def stop_when_caught(press):
        def go(key, *a, **k):
            if (live.m.read32(0x02023D74), live.m.read8(0x02023E82)) == (0x081D9A49, 1):
                raise _Caught
            return press(key, *a, **k)
        return go
    for n in range(12):                                                # the throw depends on the frame
        assert live.m.load_state_file(state)
        live.r.reset_caches()
        live.m.tick(5 + 9 * n)
        live.set_foe_hp(1)
        for name, press in real.items():
            monkeypatch.setattr(live.m, name, stop_when_caught(press))
        try:
            live.c._catch("")
        except _Caught:
            return live.r.read_enemy_lead().species_name
        finally:
            for name, press in real.items():
                monkeypatch.setattr(live.m, name, press)
    raise AssertionError("no ball held in 12 tries: the scene is not set")


@pytest.mark.parametrize("answer", ["yes", "no"])
def test_the_nickname_after_a_catch_is_the_models_to_answer(live, monkeypatch, tmp_path, answer):
    """advance_dialog pressed A through 'Give a nickname?' (which is YES, then letters on the keyboard) and answer_prompt said no box was open."""
    species = _caught_and_left_there(live, monkeypatch, tmp_path)
    before = {p.personality for p in live.r.read_party()}
    out = live.c._execute("advance_dialog", "{}")
    assert "answer_prompt('yes')" in out, out
    out = live.c._execute("answer_prompt", json.dumps({"answer": answer}))
    if answer == "yes":
        assert "enter_name" in out and live.m.read32(Addr.GMAIN_CALLBACK2) == Addr.NAMING_CB2, out
        assert "enter_name" in live.c._execute("advance_dialog", "{}")            # the open keyboard is not typed on
        live.c._execute("enter_name", json.dumps({"name": "Biscuit"}))
    else:
        assert out.startswith("Answered NO"), out
    live.c._execute("advance_dialog", "{}")
    assert live.r.detect_context() == GameContext.OVERWORLD
    new = [p for p in live.r.read_party() if p.personality not in before]
    assert len(new) == 1 and new[0].nickname.upper() == ("BISCUIT" if answer == "yes" else species.upper()), new


def test_answer_prompt_at_the_action_menu_presses_nothing(live):
    _wild(live)
    hp = live.r.read_enemy_lead().current_hp
    out = live.c._execute("answer_prompt", json.dumps({"answer": "yes"}))
    assert out.startswith("No Yes/No box is open"), out
    assert live.m.read32(Addr.BATTLE_MAIN_FUNC) == Addr.BATTLE_MAIN_ACTION_SELECT and live.r.read_enemy_lead().current_hp == hp


def _fill_the_bag(live, qty=3):
    """At least 22 different items in the Items pocket above a potion the fixture does not own. Its id."""
    have = {i for i, _ in live.r.read_items_pocket()}
    last = next(i for i in (21, 20, 22, 13) if i not in have)
    for i in [x for x in (*range(63, 72), *range(73, 80), *range(83, 87), *range(93, 99)) if x not in have][:24]:
        live.give_item(i, 1)
    live.give_item(last, qty)
    row = [i for i, _ in live.r.read_items_pocket()].index(last)
    assert row >= 22, row
    return last


def test_an_item_far_down_the_bag_is_used_on_the_first_call(live):
    _wild(live)
    potion = _fill_the_bag(live)
    _ours_at(live, 20)
    out = live.c._execute("use_item", json.dumps({"item": ITEM_NAMES[potion]}))
    assert dict(live.r.read_items_pocket()).get(potion) == 2, out


def test_a_full_restore_cures_a_benched_pokemon_at_full_hp(live):
    """It was refused as 'already at full HP — would do nothing', though it cures the status too."""
    _wild(live)
    live.give_item(19, 2)
    row = Addr.PARTY_DATA + 100
    live.m.write32(row + 0x50, 0x40)                                    # paralysed
    live.m.write16(row + 0x56, live.m.read16(row + 0x58))
    mon = live.r.read_party()[1]
    assert mon.current_hp == mon.max_hp and mon.status == "paralyzed"
    out = live.c._execute("use_item", json.dumps({"item": "Full Restore", "target": "2"}))
    assert dict(live.r.read_items_pocket()).get(19) == 1 and live.r.read_party()[1].status == "healthy", out
