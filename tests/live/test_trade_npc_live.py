"""quest('trade farfetchd') on the real game (#362): walk to Elyssa in Vermilion's second house, give the Spearow, get CH'DING the Farfetch'd."""
import json

from live.sweep_stage import post_story_team


def test_quest_trade_gives_the_spearow_for_the_farfetchd(live):
    live.load("vermilion")                                      # outside in Vermilion City, one Pokémon
    live.patch_mon(0, species=21)                               # make it the Spearow Elyssa wants (the stats stay the old ones; only the species matters to the trade)
    c = live.c
    party = live.r.read_party()
    assert [p.species_id for p in party] == [21]
    assert not live.r.read_flag(0x24D)
    assert "FARFETCH'D for a SPEAROW" in c._execute("quest", json.dumps({"name": "trade"}))
    out = ""
    for _ in range(6):
        out = c._execute("quest", json.dumps({"name": "trade farfetchd", "auto_trainers": False}))
        if live.r.read_flag(0x24D):
            break
        if live.r.detect_context().name == "IN_BATTLE":
            c._flee_battle()
    assert live.r.read_flag(0x24D), out
    species = [p.species_id for p in live.r.read_party()]
    assert 83 in species and 21 not in species and len(species) == 1, (species, out)
    assert "already made the trade" in c._execute("quest", json.dumps({"name": "trade farfetchd"}))


def test_quest_trade_gives_a_nidoran_f_for_mr_nido_in_the_underground_path_house(live):
    live.load("vermilion")
    live.patch_mon(0, species=29)                                # a Nidoran F
    c = live.c
    assert [p.species_id for p in live.r.read_party()] == [29] and not live.r.read_flag(0x24B)
    out = ""
    for _ in range(8):
        out = c._execute("quest", json.dumps({"name": "trade nidoran", "auto_trainers": False}))
        if live.r.read_flag(0x24B):
            break
        if live.r.detect_context().name == "IN_BATTLE":
            c._flee_battle()
    assert live.r.read_flag(0x24B), out
    assert [p.species_id for p in live.r.read_party()] == [32], out          # MR. NIDO, a Nidoran M


def test_quest_trade_takes_a_slowbro_for_lickitung_on_leafgreen(live):
    """The Route 18 trade's price differs by version: FireRed asks for a Golduck, this cartridge for a Slowbro."""
    post_story_team(live)
    n = len(live.r.read_party()) - 1
    live.patch_mon(n, species=80)                                # the last party member becomes the Slowbro (only the species matters to the trade)
    assert not live.r.read_flag(0x257)
    live.warp_to((3, 7), 25, 33)                                 # outside Fuchsia's Pokémon Center
    c = live.c
    out = ""
    for _ in range(8):
        out = c._execute("quest", json.dumps({"name": "trade lickitung", "auto_trainers": False}))
        if live.r.read_flag(0x257):
            break
        if live.r.detect_context().name == "IN_BATTLE":
            c._flee_battle()
    assert live.r.read_flag(0x257), out
    species = [p.species_id for p in live.r.read_party()]
    assert species[n] == 108 and 80 not in species, (species, out)
