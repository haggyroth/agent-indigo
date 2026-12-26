"""Every gift Pokémon can be named by the model, on the real game: the quest (or the prize shop) stops at 'give it a nickname?', then `answer_prompt` / `enter_name` — the model's own calls —
finish it, and the game is back on the free field with the gift's flag set. The Silph Co. Lapras and the starter have their own tests in test_live_regressions.py."""
import json

import pytest


def _call(live, tool, **args):
    return live.c._execute(tool, json.dumps(args))


def _until_asked(live, tool, **args):
    out = ""
    for _ in range(8):
        out = _call(live, tool, **args)
        if "name it yourself" in out:
            return out
        if live.r.detect_context().name == "IN_BATTLE":
            live.c._flee_battle()
    pytest.fail(f"the nickname was never offered: {out}")


def _eevee(live):
    live.load("vermilion")
    live.fly_to("Celadon City", flags=(0x2A6,))
    return "quest", {"name": "eevee"}, 0x263


def _magikarp(live):
    live.load("vermilion")
    live.fly_to("Pewter City", badges=0xFF)
    live.set_flag(0x249, False)
    live.set_money(2000)
    return "quest", {"name": "magikarp", "auto_trainers": True}, 0x249


def _hitmon(which):
    def stage(live):
        live.load("vermilion")
        for hidden in (0x060, 0x061):                                   # both balls on the table, whichever this save has taken
            live.set_flag(hidden, False)
        live.fly_to("Saffron City", badges=0xFF, flags=(0x2A6, 0x23C, 0x250, 0x500 + 317))       # Tea given, Silph over, Master Koichi beaten
        live.set_flag(0x278, False)
        return "quest", {"name": f"hitmon {which}"}, 0x278
    return stage


def _fossil(which, got, item, revived):
    def stage(live):
        live.load("vermilion")
        live.fly_to("Cinnabar Island", key_items=(item,))
        for flag in (0x273, 0x272, 0x25E):
            live.set_flag(flag, flag == got)
        return "quest", {"name": f"fossil {which}"}, revived
    return stage


def _prize(name):
    def stage(live):
        live.load("vermilion")
        live.fly_to("Celadon City", key_items=(260,))                   # the Coin Case
        live.set_flag(0x243)
        live.set_coins(9999)
        return "shop", {"item": name}, None
    return stage


GIFTS = [
    pytest.param(_eevee, 133, id="eevee"),
    pytest.param(_magikarp, 129, id="magikarp"),
    pytest.param(_hitmon("lee"), 106, id="hitmonlee"),
    pytest.param(_hitmon("chan"), 107, id="hitmonchan"),
    pytest.param(_fossil("helix", 0x273, 357, 0x2ED), 138, id="omanyte"),
    pytest.param(_fossil("dome", 0x272, 358, 0x2EC), 140, id="kabuto"),
    pytest.param(_fossil("amber", 0x25E, 354, 0x2EE), 142, id="aerodactyl"),
    pytest.param(_prize("Abra"), 63, id="abra"),
    pytest.param(_prize("Clefairy"), 35, id="clefairy"),
    pytest.param(_prize("Dratini"), 147, id="dratini"),
    pytest.param(_prize("Pinsir"), 127, id="pinsir"),
    pytest.param(_prize("Porygon"), 137, id="porygon"),
]


def _settled(live, flag):
    assert live.r.detect_context().name == "OVERWORLD"
    if flag is not None:
        assert live.r.read_flag(flag)


@pytest.mark.parametrize("stage,species", GIFTS)
def test_the_model_names_the_gift(live, stage, species):
    tool, args, flag = stage(live)
    before = live.nicknames_of(species)
    out = _until_asked(live, tool, **args)
    assert "answer_prompt('yes')" in out or "naming screen is open" in out, out
    if "answer_prompt('yes')" in out:
        yes = _call(live, "answer_prompt", answer="yes")
        assert "naming screen is open" in yes, yes
    named = _call(live, "enter_name", name="Biscuit")
    assert named == "Named it 'Biscuit'. Back on the field.", named
    after = live.nicknames_of(species)
    assert len(after) == len(before) + 1 and after.count("Biscuit") == before.count("Biscuit") + 1, (before, after)
    _settled(live, flag)


@pytest.mark.parametrize("stage,species", [GIFTS[0], GIFTS[4], GIFTS[7]])
def test_the_model_can_keep_the_species_name(live, stage, species):
    tool, args, flag = stage(live)
    before = live.nicknames_of(species)
    _until_asked(live, tool, **args)
    kept = _call(live, "answer_prompt", answer="no")
    assert kept.startswith("Kept the name") and kept.endswith("Back on the field."), kept
    after = live.nicknames_of(species)
    assert len(after) == len(before) + 1 and "AAAAAAAA" not in after and "Biscuit" not in after, after
    _settled(live, flag)


def _fill_party(live):
    """Six in the party, so the game sends the gift to the PC and asks through its box naming screen."""
    from game.constants import Addr
    first = bytes(live.m.read_range(Addr.PARTY_DATA, 100))
    pid, ot = int.from_bytes(first[:4], "little"), int.from_bytes(first[4:8], "little")
    n = live.m.read8(Addr.PARTY_COUNT)
    for slot in range(n, 6):
        own = (pid + 24 * slot) & 0xFFFFFFFF              # a personality of its own, as real ones have (a switch is confirmed by it); +24 and the matching OT keep the data readable
        copy = own.to_bytes(4, "little") + (ot ^ pid ^ own).to_bytes(4, "little") + first[8:]
        for i, b in enumerate(copy):
            live.m.write8(Addr.PARTY_DATA + slot * 100 + i, b)
    live.m.write8(Addr.PARTY_COUNT, 6)
    assert len(live.r.read_party()) == 6


@pytest.mark.parametrize("stage,species", [GIFTS[0], GIFTS[1], GIFTS[2], GIFTS[6], GIFTS[10]])
def test_the_model_names_a_gift_that_goes_to_the_pc(live, stage, species):
    tool, args, flag = stage(live)
    _fill_party(live)
    boxed = [b["nickname"] for b in live.r.read_boxes() if b["species_id"] == species]
    _until_asked(live, tool, **args)
    named = _call(live, "enter_name", name="Waffles")                   # straight from the question: enter_name says YES itself
    assert named == "Named it 'Waffles'. Back on the field.", named
    now = [b["nickname"] for b in live.r.read_boxes() if b["species_id"] == species]
    assert len(now) == len(boxed) + 1 and "Waffles" in now, (boxed, now)
    assert len(live.r.read_party()) == 6
    _settled(live, flag)


def test_nothing_else_runs_while_the_gift_waits_for_its_name(live):
    tool, args, flag = _prize("Abra")(live)
    _until_asked(live, tool, **args)
    coins = live.r.read_coins()
    again = _call(live, tool, **args)
    assert "still waiting for its name" in again and live.r.read_coins() == coins, again
    assert "still waiting for its name" in _call(live, "quest", name="eevee")
    assert _call(live, "enter_name", name="Spoon").startswith("Named it 'Spoon'.")
    _settled(live, flag)
