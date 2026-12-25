"""What was picked up is said by name, from whichever pocket it went into; what was not is said with the reason (no emulator)."""
from types import SimpleNamespace as NS

import pytest

pytest.importorskip("openai")
from agent import events  # noqa: E402
from agent.lm_studio_client import AgentClient  # noqa: E402
from agent.obstacles import Blocked  # noqa: E402
from game.memory_reader import LeafGreenReader  # noqa: E402
from game.state import GameContext  # noqa: E402

POTION, TM47, CHERI, SECRET_KEY, RARE_CANDY = 13, 335, 133, 351, 68


def _client(balls, inventory=None):
    """A field with item balls {tile: item id} (None: cannot be reached)."""
    c = AgentClient.__new__(AgentClient)
    inv, left = dict(inventory or {}), dict(balls)
    at = [None]

    def approach(x, y):
        at[0] = (x, y) if left[(x, y)] is not None else None
        return at[0] is not None

    def press(b):
        if b == "A" and at[0] in left:
            iid = left.pop(at[0])
            inv[iid] = inv.get(iid, 0) + 1
    c.reader = NS(read_inventory=lambda: dict(inv), read_item_ball_tiles=lambda: list(left), read_player_pos=lambda: (0, 0), read_flag=lambda f: False,
                  detect_context=lambda: GameContext.OVERWORLD, read_current_map=lambda: (3, 0))
    c.mgba = NS(tap=press, tick=lambda n: None)
    c._approach_adjacent, c._facing_dir, c._advance_to_control = approach, lambda *a: "Up", lambda **k: None
    c._blocked_why = lambda t, solid=False: Blocked("a Strength boulder at (9,9) is in the way", True)
    c.ltm = NS(data={})
    c._pick_hidden_here = lambda: []
    return c


@pytest.mark.parametrize("iid,name", [(POTION, "Potion"), (TM47, "TM47 Steel Wing"), (CHERI, "Cheri Berry"), (SECRET_KEY, "Secret Key")])
def test_a_find_is_named_from_every_pocket(iid, name):
    assert _client({(5, 5): iid})._pick_up_items() == f"Picked up 1 item(s): {name}."


def test_a_second_copy_is_named_too():
    assert "Cheri Berry" in _client({(5, 5): CHERI}, {CHERI: 3})._pick_up_items()


def test_one_ball_out_of_reach_does_not_hide_the_others():
    c = _client({(1, 1): None, (5, 5): TM47, (8, 8): RARE_CANDY})
    out = c._pick_up_items()
    assert "Picked up 2 item(s): TM47 Steel Wing; Rare Candy." in out
    assert "Not picked up: couldn't reach the item at (1,1): a Strength boulder at (9,9) is in the way." in out


def test_the_inventory_covers_all_five_pockets():
    r = LeafGreenReader.__new__(LeafGreenReader)
    r.read_bag, r.read_tmhm_pocket, r.read_berries_pocket, r.read_key_items = lambda: {POTION: 2}, lambda: [(TM47, 1)], lambda: [(CHERI, 4)], lambda: [SECRET_KEY]
    assert r.read_inventory() == {POTION: 2, TM47: 1, CHERI: 4, SECRET_KEY: 1}


def test_the_key_item_event_says_which(tmp_path):
    import main
    from memory.long_term import LongTermMemory
    events.reset()
    run, keys = main._RunState(), []
    run.step_count = 1
    reader = NS(read_key_items=lambda: list(keys), read_pokedex=lambda: (0, 0), read_flag=lambda f: False)
    for now in ([349], [349, SECRET_KEY]):
        keys[:] = now
        main._apply_progress(run, NS(badges=0, party_count=1, party=[], badge_bits=0), NS(badges_changed=False), reader, LongTermMemory(path=tmp_path / "p.json"))
    assert len(events.recent("key_item")) == 1 and "Secret Key" in str(events.recent("key_item")[0])
    events.reset()


def test_every_item_the_game_can_hide_or_drop_is_spelled_as_the_game_spells_it():
    from knowledge.area_facts import AREA_FACTS
    from knowledge.area_sweeps import HIDDEN
    names = {r[3] for rows in HIDDEN.values() for r in rows} | {n for f in AREA_FACTS.values() for n, *_ in f[2]}
    assert [n for n in sorted(names) if n.startswith(("Pp ", "Hp ", "Tm", "Hm", "Poke "))] == []
