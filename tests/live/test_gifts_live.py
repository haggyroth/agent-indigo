"""The completionist errands on the real game: each quest travels from Pallet Town, takes its reward and leaves the game's own flags set. The story state it starts from is staged."""
import json

import pytest

from agent import ra
from game.constants import Addr
from game.state import GameContext
from knowledge import gifts
from live import sweep_stage
from live.sweep_stage import post_story_team


def _stage(live) -> None:
    """A post-story team in Pallet Town, the first three islands open and no trainer left to stop it."""
    post_story_team(live)
    live.set_var(0x4076, 4)
    live.set_var(0x4071, 4)
    live.set_var(0x407B, 5)
    live.set_var(0x407E, 3)                                                  # the Seagallop sails from Vermilion: the S.S. Anne scene is over
    live.give_key_item(367)                                                  # Tri-Pass
    for flag in (0x079, 0x07E, 0x091):                                       # Three Island's biker gang has left the road
        live.set_flag(flag)
    live.defeat_all_trainers()
    live.warp_to((3, 0), 6, 8)


def _quest(live, name: str, calls: int = 10) -> str:
    out = ""
    for _ in range(calls):
        live.repel()
        live.heal_hp()
        out = live.c._execute("quest", json.dumps({"name": name}))
        if live.r.detect_context() == GameContext.IN_BATTLE:
            assert sweep_stage.win_battle(live), out
            continue
        if out.startswith(("Got ", "You already")) or f"call quest('{name}')" not in out:
            break
    return out


def _clear(live, *flags) -> None:
    for flag in flags:
        live.set_flag(flag, False)


ERRANDS = {
    "town_map": lambda live: live.set_var(gifts.VAR_RIVALS_HOUSE, 1),
    "route1_potion": lambda live: None,
    "everstone": lambda live: live.set_dex(20),
    "amulet_coin": lambda live: live.set_dex(40),
    "powder_jar": lambda live: live.set_flag(gifts.FLAG_SYS_GOT_BERRY_POUCH),
    "nugget": lambda live: live.national_dex(),
    "rock_smash": lambda live: live.set_flag(gifts.FLAG_VISITED_ONE_ISLAND),
    "thirsty_girl": lambda live: live.set_money(5000),
    "gift_coins": lambda live: (live.set_flag(gifts.FLAG_GOT_COIN_CASE), live.give_key_item(260), live.set_coins(0)),
    "vs_seeker": lambda live: None,
}


@pytest.mark.parametrize("name", list(ERRANDS))
def test_an_errand_fetches_its_reward(live, name):
    gift = gifts.BY_KEY[name]
    _stage(live)
    _clear(live, *gift.flags)
    ERRANDS[name](live)
    assert not gifts.collected(gift, live.r.read_flag, live.r.read_var) or name == "town_map"
    out = _quest(live, name)
    assert gifts.collected(gift, live.r.read_flag, live.r.read_var), (out, live.r.read_current_map(), live.r.read_player_pos())
    assert out.startswith("Got "), out
    assert ra.states(live.r, live.c.ltm)[gift.achievement] == "yes", out
    assert live.r.detect_context() == GameContext.OVERWORLD
    assert "already have" in _quest(live, name, calls=1)


def test_the_route_22_rival_is_fought_by_walking_to_him(live):
    _stage(live)
    live.set_var(gifts.VAR_ROUTE22, 1)
    live.set_flag(0x04F)                                                     # FLAG_HIDE_ROUTE_22_RIVAL, set as on a real game: the trigger adds him anyway
    _clear(live, *gifts.RIVAL_ROUTE22_FLAGS)
    out = ""
    for _ in range(6):
        live.repel()
        live.heal_hp()
        out = live.c._execute("quest", json.dumps({"name": "rival_route22"}))
        if live.r.detect_context() == GameContext.IN_BATTLE:
            break
    assert live.r.detect_context() == GameContext.IN_BATTLE, (out, live.r.read_current_map(), live.r.read_player_pos())
    assert sweep_stage.win_battle(live)
    live.c._execute("advance_dialog", "{}")
    assert any(live.r.read_flag(f) for f in gifts.RIVAL_ROUTE22_FLAGS)
    assert ra.states(live.r, live.c.ltm)[34777] == "yes"
    assert "already beat" in live.c._execute("quest", json.dumps({"name": "rival_route22"}))


def test_a_berry_is_given_from_the_berry_pouch(live):
    import json
    live.load("post_misty")
    live.give_key_item(Addr.BERRY_POUCH_ITEM)
    sb1, k16 = live.m.read32(Addr.SAVEBLOCK1_PTR), live.r._encryption_key() & 0xFFFF
    for i, (iid, qty) in enumerate([(139, 3), (142, 2), (141, 1)]):          # Oran, Sitrus, Lum
        live.m.write16(sb1 + Addr.BERRIES_OFFSET + 4 * i, iid)
        live.m.write16(sb1 + Addr.BERRIES_OFFSET + 4 * i + 2, qty ^ k16)
    who = live.r.read_party()[0]
    out = live.c._execute("give_item", json.dumps({"item": "Sitrus Berry", "pokemon": "1"}))
    assert "now holds Sitrus Berry" in out, out
    assert live.r.read_party()[0].held_item == 142
    assert dict(live.r.read_berries_pocket()).get(142) == 1
    assert live.r.read_party()[0].personality == who.personality


def test_vitamins_raise_the_stat_until_the_cap_and_then_are_kept(live):
    live.load("post_misty")
    live.give_item(64, 15)                                                     # Protein
    before = live.r.read_party()[0]
    out = live.c._execute("use_item", json.dumps({"item": "Protein", "target": "1"}))
    after = live.r.read_party()[0]
    assert out.startswith("Used Protein on") and "Attack" in out and "effort points" in out, out
    assert after.evs[1] == before.evs[1] + 10
    for _ in range(12):
        out = live.c._execute("use_item", json.dumps({"item": "Protein", "target": "1"}))
        if not out.startswith("Used"):
            break
    assert "can't take any more" in out, out
    assert live.r.read_party()[0].evs[1] >= 100
    assert dict(live.r.read_items_pocket()).get(64, 0) >= 4                    # nothing was wasted at the cap
