"""A level-up's new move is offered to the Pokémon being given Exp (gBattleStruct->expGetterMonId), not to the lead (no emulator).

The driver judged every prompt by party[0]: a switched-in Pikachu lost Thunderbolt for Quick Attack because the LEAD's slot 1 was its weakest move, and with a lead that knows fewer
than four moves the prompt was not seen at all."""
from types import SimpleNamespace as NS

import pytest

pytest.importorskip("openai")
from agent.lm_studio_client import AgentClient  # noqa: E402
from game.constants import MOVE_NAMES, Addr  # noqa: E402
from game.memory_reader import LeafGreenReader  # noqa: E402

QUICK_ATTACK = 98


def mon(name, sid, moves, level=11):
    return NS(species_name=name, nickname=name.upper(), species_id=sid, level=level, move_ids=[m for m in moves if m], move_names=[MOVE_NAMES[m] for m in moves if m])


def client(lead_moves, getter=1, offered=QUICK_ATTACK):
    c = AgentClient.__new__(AgentClient)
    mem = {Addr.LEARN_MOVE_STATE: 1, Addr.GMAIN_CALLBACK2: Addr.CB2_BATTLE, Addr.BATTLE_SCRIPT_PTR: Addr.SCRIPT_LEARN_DELETE, Addr.MOVE_TO_LEARN: offered}
    c.mgba = NS(read8=mem.__getitem__, read16=mem.__getitem__, read32=mem.__getitem__, tap=lambda b: None, tick=lambda n=1: None, hold=lambda b, n: None)
    party = [mon("Bulbasaur", 1, lead_moves), mon("Pikachu", 25, [85, 45, 39, 86])]          # Thunderbolt, Growl, Tail Whip, Thunder Wave
    c.reader = NS(read_exp_getter=lambda: getter, read_party=lambda: party)
    c._wait_idle = lambda: None
    return c, party, mem


@pytest.mark.parametrize("lead_moves", [[45, 22, 75, 33], [33, 22, 75, 45], [33, 45, 0, 0], [98, 22, 75, 33]])
def test_the_move_to_forget_is_picked_from_the_learners_own_moves(lead_moves):
    c, _, _ = client(lead_moves)                                  # the last lead even knows the offered move already
    picked = []
    c._accept_forget_slot = lambda slot: picked.append(slot) or True
    assert c._delete_box_live() and c._learn_would_accept()
    assert c._resolve_move_learn() == "PIKACHU learned Quick Attack (forgot Growl)"
    assert picked == [1]


def test_no_offer_when_nobody_is_being_given_exp():
    c, _, _ = client([45, 22, 75, 33], getter=None)
    assert c._offered_move() == 0 and not c._delete_box_live() and not c._learn_would_accept()


def test_an_index_past_the_party_is_not_an_offer():
    c, _, _ = client([45, 22, 75, 33], getter=4)
    assert c._offered_move() == 0 and not c._delete_box_live()


def _summary_opens(c, mem):
    """A at the box opens the KNOWN MOVES summary with the cursor on slot 1."""
    mem[Addr.SUMMARY_MOVE_CURSOR] = 1

    def tap(_button):
        mem[Addr.LEARN_MOVE_STATE], mem[Addr.GMAIN_CALLBACK2] = 2, 0
    c.mgba.tap = tap


def test_accepting_reports_success_only_once_the_learner_knows_the_move():
    c, party, mem = client([45, 22, 75, 33])
    _summary_opens(c, mem)
    assert c._accept_forget_slot(1) is False                      # the move never arrived
    c, party, mem = client([45, 22, 75, 33])
    _summary_opens(c, mem)
    party[0].move_ids = [98, 22, 75, 33]                          # …and the lead knowing it proves nothing
    assert c._accept_forget_slot(1) is False
    c, party, mem = client([45, 22, 75, 33])
    _summary_opens(c, mem)
    open_summary = c.mgba.tap

    def tap(button):
        if mem[Addr.LEARN_MOVE_STATE] == 2:
            party[1].move_ids = [85, 98, 39, 86]
        open_summary(button)
    c.mgba.tap = tap
    assert c._accept_forget_slot(1) is True


def test_the_same_move_offered_to_the_next_pokemon_is_a_new_offer():
    from game.state import GameContext
    c, party, _ = client([45, 22, 75, 33], getter=0)
    c.reader.detect_context = lambda: GameContext.IN_BATTLE
    c._learn_in_battle, c._offer_learner, c._offer_resolved = True, 0, QUICK_ATTACK
    c._drive_pending_learn = lambda: "drove"
    assert c._maybe_drive_learn() is None                         # the lead's own offer, already answered
    c.reader.read_exp_getter = lambda: 1
    assert c._maybe_drive_learn() == "drove"


def _in_battle(c):
    from game.state import GameContext
    c.reader.detect_context = lambda: GameContext.IN_BATTLE
    c.drives = []
    c._drive_pending_learn = lambda: c.drives.append(c.reader.read_exp_getter()) or "drove"


def test_an_offer_already_handled_stays_handled_while_nobody_is_being_given_exp():
    """Live (Vermilion, the S.S. Anne fights): between two KOs nobody is being given Exp. Taking that for "the offer cleared" forgot that Sweet Scent had been dealt with, and the
    next level-up without a move of its own set the driver off on it again."""
    c, party, mem = client([33, 45, 73, 22], getter=None, offered=230)
    mem[Addr.BATTLE_SCRIPT_PTR] = 0x081D8000                      # an ordinary battle: no prompt is running
    _in_battle(c)
    assert c._maybe_drive_learn() is None                         # battle start: 230 is left over from before
    for getter in (0, 1, None):
        c.reader.read_exp_getter = lambda g=getter: g
        assert c._maybe_drive_learn() is None
    party[0].level += 1                                           # a level-up that brings no move
    for getter in (0, 1, None):
        c.reader.read_exp_getter = lambda g=getter: g
        assert c._maybe_drive_learn() is None, getter
    assert c.drives == []
    mem[Addr.MOVE_TO_LEARN], mem[Addr.BATTLE_SCRIPT_PTR] = QUICK_ATTACK, Addr.SCRIPT_LEARN_START
    c.reader.read_exp_getter = lambda: 0
    assert c._maybe_drive_learn() == "drove" and c.drives == [0]  # …and a real new one still is


@pytest.mark.parametrize("base,slot,expect", [(0x02000010, 0, 0), (0x02000010, 5, 5), (0x02000010, 6, None), (0, 1, None), (0x08000000, 1, None)])
def test_reading_the_exp_getter(base, slot, expect):
    r = LeafGreenReader.__new__(LeafGreenReader)
    mem = {Addr.BATTLE_STRUCT_PTR: base, base + Addr.EXP_GETTER_OFFSET: slot}
    r.client = NS(read32=mem.__getitem__, read8=mem.__getitem__)
    assert r.read_exp_getter() == expect
