"""A completionist run collects EVERY hidden item (knowledge.area_sweeps.HIDDEN), read from the game's own flags: by facing the tile, through the Itemfinder for the ones underfoot,
and as coins in the Game Corner."""
import pytest

from game.constants import Addr
from knowledge import sweeps
from knowledge.area_sweeps import AREAS
from knowledge.run_modes import COMPLETIONIST, HALL_OF_FAME
from live import sweep_stage

ITEMFINDER, COIN_CASE_FLAG = 261, 0x243
CAPE_BRINK, GAME_CORNER = (3, 47), (10, 14)


def _completionist(live):
    """A post-story team, in completionist mode; the runtime is shared, so the caller puts the mode back."""
    sweep_stage.post_story_team(live)
    live.set_var(0x4076, 5)
    live.c.run_mode = COMPLETIONIST
    live.c.ltm.data.pop("hidden_taken", None)


def _national_dex(live) -> None:
    """What EnableNationalPokedex writes: the flag, the var and the Pokédex's magic byte (all three are checked)."""
    live.set_flag(0x840)
    live.set_var(0x404E, 0x6258)
    live.m.write8(live.m.read32(Addr.SAVEBLOCK2_PTR) + 0x18 + 3, 0xB9)        # gSaveBlock2Ptr->pokedex.nationalMagic


def _pick_up(live, mp) -> str:
    out = ""
    for _ in range(12):
        live.repel()
        live.heal_hp()
        out += live.c._execute("pick_up_items", "{}") + "\n"
        if live.r.detect_context().name == "IN_BATTLE":
            assert sweep_stage.win_battle(live), out
            continue
        if not sweeps.open_hidden(mp, live.r.read_flag):
            break
    return out


def test_the_underfoot_pp_max_on_cape_brink_needs_the_itemfinder_then_digs_up(live):
    _completionist(live)
    try:
        live.warp_to((3, 0), 6, 8)
        live.warp_to(CAPE_BRINK, 16, 30)
        live.defeat_all_trainers()
        for f, *_ in sweeps.HIDDEN[CAPE_BRINK]:
            live.set_flag(f, False)
        spots = [r for r in sweeps.open_hidden(CAPE_BRINK, live.r.read_flag) if r[4]]
        assert [(r[1], r[2]) for r in spots] == [(16, 28)]
        out = live.c._execute("pick_up_items", "{}")
        assert "Itemfinder" in out and not live.r.read_flag(spots[0][0]), out

        live.give_key_item(ITEMFINDER)
        out = _pick_up(live, CAPE_BRINK)
        assert not sweeps.open_hidden(CAPE_BRINK, live.r.read_flag), out
    finally:
        live.c.run_mode = HALL_OF_FAME


def test_the_game_corner_coins_are_hidden_items_too(live):
    _completionist(live)
    try:
        live.set_flag(COIN_CASE_FLAG)
        live.warp_to((3, 0), 6, 8)
        live.warp_to(GAME_CORNER, 7, 8)
        for f, *_ in sweeps.HIDDEN[GAME_CORNER]:
            live.set_flag(f, False)
        before = live.r.read_coins()
        out = _pick_up(live, GAME_CORNER)
        assert not sweeps.open_hidden(GAME_CORNER, live.r.read_flag), out
        assert live.r.read_coins() - before == 260, out                  # the twelve piles
        assert "coins (hidden)" in out
    finally:
        live.c.run_mode = HALL_OF_FAME


def test_a_completionist_sweep_takes_the_hidden_items_and_the_other_modes_leave_them(live):
    area = "Viridian Forest"
    hidden = [f for f, *_ in sweeps.area_hidden(area)]
    _completionist(live)
    try:
        sweep_stage.stage(live, area)
        for f in hidden:
            live.set_flag(f, False)
        live.c.run_mode = HALL_OF_FAME
        sweep_stage.clear(live, area)
        assert not any(live.r.read_flag(f) for f in hidden)

        live.c.run_mode = COMPLETIONIST
        trainers, items, out = sweep_stage.clear(live, area)
        assert not trainers and not items and all(live.r.read_flag(f) for f in hidden), (trainers, items, out)
        assert "hidden item is done" in out
    finally:
        live.c.run_mode = HALL_OF_FAME


# ── the ones a plain walk cannot get to ─────────────────────────────────────────────────────────
@pytest.mark.parametrize("area, spots", [
    ("Routes 16-18, Celadon (Cycling Road)", [(3, 35, 18, 83), (3, 35, 4, 68), (3, 35, 14, 157)]),       # on the slope: B held, faced from above
    ("Routes 9-10", [(3, 28, 10, 19)]),                                           # the only tile beside it is a Cut tree
    ("Two-Three Island (Cape Brink, Bond Bridge, Berry Forest)", [(3, 14, 5, 13), (2, 34, 21, 3)]),      # in through Bond Bridge; a cave
    ("Six Island region", [(3, 18, 9, 7)]),                                                             # in from the Water Path's side
    ("Seven Island region", [(3, 63, 8, 29)]),                                                          # on a raised step: only the tile at its own height faces it
])
def test_a_sweep_reaches_the_awkward_hidden_items(live, area, spots):
    _completionist(live)
    try:
        sweep_stage.stage(live, area)
        live.give_key_item(ITEMFINDER)
        _national_dex(live)                                             # the Dunsparce Tunnel is dug out only with it
        live.defeat_all_trainers()
        for flag in AREAS[area]["items"]:
            live.set_flag(flag)
        wanted = []
        for flag, (mb, mi), x, y in sweeps.area_hidden(area):
            target = (mb, mi, x, y) in spots
            live.set_flag(flag, not target)
            if target:
                wanted.append(flag)
        assert len(wanted) == len(spots)
        out = ""
        for _ in range(3):
            out = sweep_stage.clear(live, area)[2]
            if all(live.r.read_flag(f) for f in wanted):
                break
        assert all(live.r.read_flag(f) for f in wanted), ([f for f in wanted if not live.r.read_flag(f)], out)
    finally:
        live.c.run_mode = HALL_OF_FAME


def test_the_dunsparce_tunnel_nugget_waits_for_the_national_dex_and_says_so(live):
    area = "Two-Three Island (Cape Brink, Bond Bridge, Berry Forest)"
    _completionist(live)
    try:
        sweep_stage.stage(live, area)
        live.give_key_item(ITEMFINDER)
        live.defeat_all_trainers()
        for flag in AREAS[area]["items"]:
            live.set_flag(flag)
        for flag, (mb, mi), x, y in sweeps.area_hidden(area):
            live.set_flag(flag, (mb, mi) != (2, 34))
        out = sweep_stage.clear(live, area)[2]
        assert "National Pokédex" in out, out
    finally:
        live.c.run_mode = HALL_OF_FAME
