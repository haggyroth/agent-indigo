"""What a battle is called, and when it ends: the reports behind runs 20261223-004824 / -024735 (a Ditto logged as a Snorlax, two battles booked as one, a lead named from garbage)."""
import types

import pytest

pytest.importorskip("openai")
from agent.lm_studio_client import AgentClient  # noqa: E402
from game.constants import Addr  # noqa: E402
from game.state import GameContext, PokemonStatus, shown_name, true_species  # noqa: E402


def mon(name="Raticate", sid=20, level=36, hp=91, mx=91, **kw):
    return PokemonStatus(slot=0, level=level, current_hp=hp, max_hp=mx, status="healthy", species_id=sid, species_name=name,
                         move_ids=[162, 0, 0, 0], move_names=["Super Fang", "", "", ""], pp=[10, 0, 0, 0], **kw)


def test_a_transformed_foe_is_named_for_what_it_is():
    ditto = mon("Snorlax", 143, true_id=132, true_name="Ditto")
    assert true_species(ditto) == (132, "Ditto") and shown_name(ditto) == "Ditto (as Snorlax)"
    assert true_species(mon()) == (20, "Raticate") and shown_name(mon()) == "Raticate"


class Mem:
    def __init__(self, main=0, outcome=1, flags=0):
        self.main, self.outcome, self.flags, self.ticks = main, outcome, flags, 0

    def read32(self, a): return {Addr.BATTLE_MAIN_FUNC: self.main, Addr.BATTLE_TYPE_FLAGS: self.flags}.get(a, 0)
    def read8(self, a): return self.outcome if a == Addr.BATTLE_OUTCOME else 0
    def tick(self, n=1): self.ticks += n


def _client(mem, reader):
    c = AgentClient.__new__(AgentClient)
    c.mgba, c.reader = mem, reader
    return c


def test_the_lead_note_waits_out_a_garbled_party_and_names_who_the_game_sends_out():
    garbage, good, bench = mon("#5399", 5399, valid=False), mon(nickname="Nibbles"), mon("Raichu", 26, 37, 104, 104, nickname="Zapper")
    reads = [[garbage, bench], [garbage, bench], [good, bench]]
    reader = types.SimpleNamespace(read_party_fresh=lambda: reads.pop(0) if len(reads) > 1 else reads[0],
                                   read_active_battle_species=lambda: 26, read_active_battle_personality=lambda: 0)      # Raichu fought last
    mem = Mem()
    note = _client(mem, reader)._lead_note()
    assert "Nibbles(Raticate) L36 91/91" in note and "Super Fang" in note and "#5399" not in note and mem.ticks > 0
    mem.main = Addr.BATTLE_MAIN_ACTION_SELECT                                 # at a turn the battler IS current
    assert "Zapper(Raichu)" in _client(mem, reader)._lead_note()


def test_a_party_that_never_reads_cleanly_names_nobody():
    reader = types.SimpleNamespace(read_party_fresh=lambda: [mon("#5399", 5399, valid=False)])
    assert _client(Mem(), reader)._lead_note() == ""


def test_the_lead_is_the_first_one_able_to_fight():
    reader = types.SimpleNamespace(read_party_fresh=lambda: [mon(hp=0), mon("Raichu", 26)])
    assert "Raichu" in _client(Mem(), reader)._lead_note()


@pytest.mark.parametrize("flags,kind", [(Addr.BATTLE_TYPE_TRAINER, "a TRAINER battle"), (0, "a wild battle")])
def test_a_battle_that_follows_at_once_is_reported_and_the_first_is_booked_before_it(monkeypatch, flags, kind):
    from agent import events
    order = []
    c = _client(Mem(flags=flags), None)
    monkeypatch.setattr(events, "observe", lambda r, ltm=None: order.append("booked"))
    c._settle_evolution = lambda: order.append("evolution")
    c._advance_to_control = lambda tries: order.append("text") or GameContext.IN_BATTLE
    c._battle_settle = lambda: "It's your turn. Opponent: Poliwag 64/64."
    out = c._after_battle()
    assert order == ["booked", "evolution", "text"]
    assert "ANOTHER" in out and kind in out and "Poliwag" in out and "back on the field." not in out.split("ANOTHER")[0]
    c._advance_to_control = lambda tries: GameContext.OVERWORLD
    assert c._after_battle() == ""
