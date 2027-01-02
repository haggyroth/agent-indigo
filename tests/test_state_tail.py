"""Terse tool results carry a state tail, so the model does not burn an LLM round on read_game_state (agent/state_tail.py)."""
import types

import pytest

from agent.state_tail import TAIL_TOOLS, UNCHANGED, foe_named, state_tail


def _mon(species_id=7, name="Squirtle", hp=20, max_hp=20):
    return types.SimpleNamespace(species_id=species_id, species_name=name, current_hp=hp, max_hp=max_hp)


class _Reader:
    def __init__(self, ctx="OVERWORLD", pos=(5, 6), party=None, foe=None, map_=(3, 0)):
        self.ctx, self.pos, self.party, self.foe, self.map_ = ctx, pos, party or [_mon()], foe, map_
        self.active = self.party[0].species_id

    def read_state(self):
        return types.SimpleNamespace(context=types.SimpleNamespace(name=self.ctx), map_bank=self.map_[0], map_id=self.map_[1],
                                     player_x=self.pos[0], player_y=self.pos[1], party=self.party)

    def read_active_battle_species(self):
        return self.active

    def read_enemy_lead(self):
        return self.foe


def test_first_tail_is_the_state_line():
    text, sig = state_tail(_Reader(), None)
    assert text.startswith("[OVERWORLD · ") and "(5,6)" in text and "Squirtle 20/20" in text
    assert sig is not None


def test_unchanged_state_says_so():
    r = _Reader()
    _, sig = state_tail(r, None)
    text, sig2 = state_tail(r, sig)
    assert text == UNCHANGED and sig2 == sig


@pytest.mark.parametrize("change", ["pos", "ctx", "hp", "map"])
def test_any_change_reports_the_state_again(change):
    r = _Reader()
    _, sig = state_tail(r, None)
    if change == "pos":
        r.pos = (5, 5)
    elif change == "ctx":
        r.ctx = "TRANSITIONING"
    elif change == "hp":
        r.party[0].current_hp = 3
    else:
        r.map_ = (3, 1)
    text, _ = state_tail(r, sig)
    assert text.startswith("[") and text != UNCHANGED


def test_battle_tail_names_the_active_battler_and_the_foe():
    lead, active = _mon(7, "Squirtle"), _mon(25, "Pikachu", 11, 30)
    r = _Reader("IN_BATTLE", party=[lead, active], foe=_mon(19, "Rattata", 4, 9))
    r.active = 25
    text, _ = state_tail(r, None)
    assert "Pikachu 11/30" in text and "Squirtle" not in text and "foe Rattata 4/9" in text


def test_fainted_active_battler():
    text, _ = state_tail(_Reader(party=[_mon(hp=0)]), None)
    assert "Squirtle fainted" in text


def test_unreadable_state_gives_no_tail_and_keeps_the_signature():
    class Broken:
        def read_state(self):
            raise RuntimeError("memory read failed")
    assert state_tail(Broken(), ("old",)) == ("", ("old",))
    assert state_tail(None, ("old",)) == ("", ("old",))


def test_the_chatty_tools_are_covered_and_the_self_reporting_ones_are_not():
    assert {"press_button", "wait_frames", "advance_dialog", "use_move"} <= TAIL_TOOLS
    assert not {"go_to", "walk_to", "heal", "shop", "read_game_state"} & TAIL_TOOLS


def test_a_new_trainer_battle_names_the_trainer():
    r = _Reader("IN_BATTLE", foe=_mon(114, "Tangela", 60, 60))
    r.read_trainer_opponent = lambda: (417, "LEADER", "ERIKA")
    r.read_enemy_party = lambda: [_mon(70, "Victreebel"), _mon(114, "Tangela"), _mon(45, "Vileplume")]
    text, sig = state_tail(r, None, battle_began=True)
    assert "foe Tangela 60/60" in text and "GYM LEADER Erika of Celadon" in text and "3 of 3" in text
    assert "Erika" in state_tail(r, sig, battle_began=True)[0]           # never "unchanged" for a battle that has just begun
    r.read_trainer_opponent = lambda: None
    assert "You are battling" not in state_tail(r, None, battle_began=True)[0]


def test_a_result_that_names_the_foe_needs_no_tail():
    r = _Reader("IN_BATTLE", foe=_mon(41, "Zubat"))
    assert foe_named(r, "A wild Zubat L8 (HP 25/25) appeared.") and not foe_named(r, "A gym battle started — play it.")
    assert not foe_named(_Reader(), "anything") and not foe_named(None, "anything")


# ── wired into the step loop ─────────────────────────────────────────────────────────────────────

openai = pytest.importorskip("openai")
from tests.test_tool_loop_robustness import _make_client, _tool_call  # noqa: E402


def _tool_results(client):
    return [m["content"] for m in client.messages if m["role"] == "tool"]


def test_step_appends_the_tail_once_state_moves_and_unchanged_otherwise(monkeypatch):
    reader = _Reader()
    client = _make_client([[_tool_call("a", "press_button", "{}")], [_tool_call("b", "press_button", "{}")], [_tool_call("c", "wait_frames", "{}")], None])
    client.reader = reader

    def execute(name, _args):
        if name == "press_button" and reader.pos == (5, 6):
            reader.pos = (5, 5)                    # the first press moves the player; the second does not
        return "ok"
    monkeypatch.setattr(client, "_execute", execute)
    client.step("obs")

    first, second, third = _tool_results(client)
    assert first.startswith("ok [OVERWORLD · ") and "(5,5)" in first
    assert second == f"ok {UNCHANGED}" and third == f"ok {UNCHANGED}"


def test_step_leaves_self_reporting_tools_alone_and_read_game_state_syncs_the_signature(monkeypatch):
    reader = _Reader()
    client = _make_client([[_tool_call("a", "go_to", "{}")], [_tool_call("b", "read_game_state", "{}")], [_tool_call("c", "press_button", "{}")], None])
    client.reader = reader
    monkeypatch.setattr(client, "_execute", lambda name, _a: "state-json" if name == "read_game_state" else "arrived")

    def move_then_read(name, _a):
        if name == "go_to":
            reader.pos = (9, 9)
        return "state-json" if name == "read_game_state" else "arrived" if name == "go_to" else "ok"
    monkeypatch.setattr(client, "_execute", move_then_read)
    client.step("obs")

    goto, read, press = _tool_results(client)
    assert goto == "arrived" and read == "state-json"      # no tail on either
    assert press == f"ok {UNCHANGED}"                      # the read_game_state told the model everything already


def test_in_a_league_room_the_tail_says_which_call_does_the_walking():
    text, _ = state_tail(_Reader(map_=(1, 75)), None)
    assert "quest('elite_four')" in text
    assert "quest('elite_four')" not in state_tail(_Reader(), None)[0]
    assert "quest('elite_four')" not in state_tail(_Reader("IN_BATTLE", foe=_mon(19, "Rattata"), map_=(1, 75)), None)[0]
