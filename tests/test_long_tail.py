"""The completionist long tail (#357): the roaming beast, Selphy, the photo printer, choosing a ball, the Sevii names and the Pokédex past Kanto."""
from types import SimpleNamespace

import pytest

from game.constants import SPECIES_NAMES, Addr
from knowledge import completion, dex_plan, gates, objectives, one_shot
from knowledge.national_sources import NATIONAL_EVOLUTIONS, NATIONAL_WILD
from knowledge.navigation import MAP_NAMES

# ── choosing a ball ──────────────────────────────────────────────────────────────────────────────


def test_balls_are_found_by_any_way_of_saying_them():
    assert one_shot.ball_id("Master Ball") == 1 and one_shot.ball_id("ultra") == 2 and one_shot.ball_id("poke ball") == 4 and one_shot.ball_id("Poké Ball") == 4
    assert one_shot.ball_id("premier") == 12 and one_shot.ball_id("beach ball") is None


def test_the_roaming_beast_advice_says_ball_first_and_never_roar():
    text = one_shot.roamer_protocol(243, 150, 162, {one_shot.MASTER_BALL: 1, one_shot.ULTRA_BALL: 3})
    assert "Raikou" in text and "catch(ball='Master Ball')" in text and "Roar" in text and "NEVER knock it out" in text
    assert "catch(ball='Ultra Ball')" in one_shot.roamer_protocol(244, 150, 162, {one_shot.ULTRA_BALL: 3})
    assert "no Poké Balls" in one_shot.roamer_protocol(245, 150, 162, {})
    assert one_shot.roamer_protocol(243, 0, 162, {}) == ""


pytest.importorskip("openai")
from agent.lm_studio_client import AgentClient  # noqa: E402


def _client(**reader):
    c = AgentClient.__new__(AgentClient)
    c.reader = SimpleNamespace(**reader)
    return c


def test_the_top_ball_is_never_the_master_ball_unless_it_is_named():
    c = _client(read_balls_pocket=lambda: [(1, 1), (2, 5)])
    assert c._choose_ball("") == (2, 1, "")
    assert c._choose_ball("master ball") == (1, 0, "")
    item, row, why = c._choose_ball("Great Ball")
    assert not item and "No 'Great Ball'" in why and "Ultra Ball" in why
    only = _client(read_balls_pocket=lambda: [(1, 1)])
    assert "catch(ball='Master Ball')" in only._choose_ball("")[2] and only._choose_ball("Master Ball") == (1, 0, "")
    assert "No Poké Balls" in _client(read_balls_pocket=lambda: [])._choose_ball("")[2]


def test_no_code_flees_or_fights_the_roaming_beast():
    c = AgentClient.__new__(AgentClient)
    flags = {"v": Addr.BATTLE_TYPE_ROAMER}
    c.mgba = SimpleNamespace(read32=lambda a: flags["v"])
    assert c._wild_roamer() and c._protected_wild()
    flags["v"] = 0
    assert not c._wild_roamer() and not c._protected_wild()
    flags["v"] = Addr.BATTLE_TYPE_ROAMER | Addr.BATTLE_TYPE_TRAINER
    assert not c._wild_roamer()


# ── the three scripts ────────────────────────────────────────────────────────────────────────────


def test_quest_dispatches_the_new_scripts():
    c = AgentClient.__new__(AgentClient)
    c._roamer_quest, c._selphy_quest, c._trainer_card_quest = (lambda: "r"), (lambda: "s"), (lambda: "t")
    assert (c._quest_tool("roamer"), c._quest_tool("selphy"), c._quest_tool("trainer_card"), c._quest_tool("Trainer_Card")) == ("r", "s", "t", "t")


def _overworld(**reader):
    from game.state import GameContext
    return _client(detect_context=lambda: GameContext.OVERWORLD, **reader)


def test_the_roamer_hunt_says_why_it_cannot_start():
    assert "No beast is roaming yet" in _overworld(read_flag=lambda n: False)._roamer_quest()
    out = {"species": 243, "active": False, "map": (0, 0)}
    base = dict(read_flag=lambda n: True, read_roamer=lambda: out)
    assert "already caught Raikou" in _overworld(read_dex_owned_national=lambda n: True, **base)._roamer_quest()
    assert "gone for good" in _overworld(read_dex_owned_national=lambda n: False, **base)._roamer_quest()
    out["active"] = True
    assert "Not ready for Raikou" in _overworld(read_balls_pocket=lambda: [], read_money=lambda: 0, **base)._roamer_quest()


def test_selphy_says_when_she_is_done_or_still_lost():
    done = _overworld(read_var=lambda n: {0x403B: 11, 0x4036: 0}.get(n, 0), read_flag=lambda n: False)
    assert "already brought Selphy" in done._selphy_quest()
    lost = _overworld(read_var=lambda n: 0, read_flag=lambda n: n == 0x094)
    lost._sv_at = lambda target, *a: f"on the way to {target}"
    assert lost._selphy_quest() == "on the way to (2, 22)"                                    # she is lost: the quest goes to the far end of the Lost Cave
    home = _overworld(read_var=lambda n: 0, read_flag=lambda n: n in (0x093, 0x094))         # found and walked home: the resort sprite is hidden again
    home._go_to_map_tuple = lambda *a: "on the way"
    assert home._selphy_quest() == "on the way"


def test_the_printer_needs_fifty_and_prints_once():
    assert "already printed" in _overworld(read_var=lambda n: 3)._trainer_card_quest()
    assert "costs ¥50" in _overworld(read_var=lambda n: 0, read_money=lambda: 49)._trainer_card_quest()


# ── the achievement checks that read something new ───────────────────────────────────────────────


def test_selphy_the_printer_and_the_gates_are_read_from_variables():
    from agent import ra
    seen = {0x4036: 0, 0x403B: 11, 0x4043: 3, 0x4062: 1}
    check = ra.make_check(SimpleNamespace(read_var=seen.get, read_flag=lambda n: False, read_game_stat=lambda i: 0), SimpleNamespace(data={}))
    assert check(("selphy", 1)) and check(("var_set", 0x4043)) and check(("var_is", (0x4062, 1)))
    seen.update({0x4036: 25, 0x4043: 0, 0x4062: 0})
    assert not check(("selphy", 1)) and not check(("var_set", 0x4043)) and not check(("var_is", (0x4062, 1)))


def test_evidence_that_does_not_last_is_kept_in_the_journal():
    from agent import ra
    seen = {0x4036: 0, 0x403B: 11}
    reader = SimpleNamespace(read_var=lambda n: seen.get(n, 0), read_flag=lambda n: False)
    ltm = SimpleNamespace(data={})
    assert ra.states(reader, ltm)[541983] == "yes" and ltm.data["ra_latched"] == [541983]
    seen[0x4036] = 25                                                   # she asks for the next one
    assert ra.states(reader, ltm)[541983] == "yes"
    assert ra.states(reader, SimpleNamespace(data={}))[541983] == "no"


# ── the reader ───────────────────────────────────────────────────────────────────────────────────


def test_the_reader_finds_the_roaming_beast_and_the_national_numbers():
    from game.memory_reader import LeafGreenReader
    sb1, sb2 = 0x02025000, 0x02026000
    mem = {Addr.SAVEBLOCK1_PTR: sb1, Addr.SAVEBLOCK2_PTR: sb2, sb1 + Addr.ROAMER_OFFSET + 8: 244, sb1 + Addr.ROAMER_OFFSET + 0xA: 90,
           sb1 + Addr.ROAMER_OFFSET + 0xC: 50, sb1 + Addr.ROAMER_OFFSET + 0x13: 1, Addr.ROAMER_LOCATION: 3, Addr.ROAMER_LOCATION + 1: 24}
    bits = bytearray(49)
    for n in (25, 243):
        bits[(n - 1) >> 3] |= 1 << ((n - 1) & 7)
    read = lambda a: mem.get(a, 0)                                       # noqa: E731
    r = LeafGreenReader(SimpleNamespace(read8=read, read16=read, read32=read, read_range=lambda a, n: bytes(bits[:n])))
    assert r.read_roamer() == {"species": 244, "hp": 90, "level": 50, "active": True, "map": (3, 24)}
    assert r.read_dex_national_ids() == {25, 243}


# ── the Sevii Islands by name ────────────────────────────────────────────────────────────────────


def test_every_sevii_route_and_cave_has_its_own_name():
    from knowledge.ferry import ISLAND_OF_MAP
    unnamed = {m for m in ISLAND_OF_MAP if m[0] in (1, 2, 3) and m not in MAP_NAMES}
    assert unnamed == {(2, 9), (2, 11)}                                 # Trainer Tower's roof and lift are no place to set out for
    assert len(set(MAP_NAMES.values())) == len(MAP_NAMES)
    assert MAP_NAMES[(1, 109)] == "Berry Forest" and MAP_NAMES[(3, 45)] == "Kindle Road" and MAP_NAMES[(39, 0)] == "Selphy's House"


@pytest.mark.parametrize("name,target", [("Mt. Ember", (1, 97)), ("icefall cave", (1, 110)), ("Lost Cave", (2, 12)), ("Sevault Canyon", (3, 64)),
                                         ("Trainer Tower", (3, 62)), ("Cerulean Cave", (1, 72)), ("Route 1", (3, 19)), ("tower", (1, 88))])
def test_a_bare_name_finds_the_way_in_and_old_names_keep_their_meaning(name, target):
    c = _client(read_current_map=lambda: (3, 0), read_player_pos=lambda: (6, 8))
    assert c._resolve_destination(name)[0] == target


def test_the_locked_sevii_doors_say_what_opens_them():
    for mp, flag in (((1, 103), 0x089), ((1, 114), 0x2D6), ((1, 115), 0x2E3), ((1, 112), 0x08E)):
        (req,) = gates.MAP_GATES[mp]
        assert req.kind == "flag" and req.value == flag and "quest('" in req.hint


# ── beyond Kanto ─────────────────────────────────────────────────────────────────────────────────


def test_the_cartridge_alone_can_close_the_gap_from_151_to_171():
    assert len(dex_plan.OBTAINABLE_JOHTO) >= completion.NATIONAL_TARGET - completion.KANTO_DEX
    assert all(152 <= s <= 251 and s in SPECIES_NAMES for s in dex_plan.OBTAINABLE_JOHTO)
    assert not {153, 154, 208, 212} & dex_plan.OBTAINABLE_JOHTO       # no Chikorita line (not in the game), no trade-only Steelix / Scizor
    owned = set(range(1, 152))
    for sid, _text in dex_plan.national_targets(owned, limit=99):
        assert dex_plan.national_source(sid, owned)


def test_each_johto_source_says_where_or_how():
    assert "Pattern Bush" in dex_plan.national_source(167, set())[2]          # Spinarak
    assert "Tanoby Key puzzle" in dex_plan.national_source(201, set())[2]     # Unown
    assert dex_plan.national_source(169, {42})[2] == "evolve Golbat (level up with high friendship)"
    assert "get it first" in dex_plan.national_source(168, set())[2]
    assert dex_plan.national_source(196, set()) is None                       # Espeon needs a clock LeafGreen has not got
    assert all(how != "trade" or pre for pre, how in NATIONAL_EVOLUTIONS.values()) and NATIONAL_WILD


def test_the_national_line_stops_at_the_target():
    assert "NATIONAL DEX: 151/171" in dex_plan.national_line(set(range(1, 152)))
    assert dex_plan.national_line(set(range(1, 172))) == ""
    assert "(20 to go)" in dex_plan.national_view(set(range(1, 152)))


def test_the_catches_here_include_johto_once_the_national_numbers_are_read():
    g = dict(flag=lambda n: False, var=lambda n: 0, badges=255, owned=frozenset(), here=(1, 121))
    assert "Spinarak" not in [n for n, _m in objectives.catch_here(objectives.Game(**g))]
    assert "Spinarak" in [n for n, _m in objectives.catch_here(objectives.Game(national=frozenset({1}), **g))]
    assert "Spinarak" not in [n for n, _m in objectives.catch_here(objectives.Game(national=frozenset({167}), **g))]


def test_quest_dex_adds_the_national_part_once_the_dex_is_given():
    c = _client(read_dex_owned_ids=lambda: {1, 4}, read_pokedex=lambda: (2, 5), read_dex_national_ids=lambda: {1, 4}, read_flag=lambda n: n == completion.NATIONAL_DEX_FLAG)
    c.ltm = SimpleNamespace(data={})
    assert "NATIONAL POKÉDEX: 2/171" in c._quest_tool("dex")
    c.reader.read_flag = lambda n: False
    assert "NATIONAL" not in c._quest_tool("dex")
