"""The loop between badge 8 and the Elite Four (no emulator): a watched run walked the whole of Victory Road again and again — heals from the far side of the cave, a heal from 2F that
went to the Plateau, out again and flew back, a scratched lead that emptied the cave, and a grind that healed late."""
from types import SimpleNamespace as NS

import pytest

from game.state import GameContext, PokemonStatus
from knowledge.beat_readiness import NEEDS, candy_note, hard_wall
from knowledge.distance import tiles_between
from knowledge.map_graph import node_for
from knowledge.party import matchup_tier, party_needs_restock, pick_finisher

pytest.importorskip("openai")
from agent.lm_studio_client import AgentClient  # noqa: E402
from game.constants import Addr  # noqa: E402

VR_1F, VR_2F, ROUTE_23, PLATEAU_PC, POCKET = (1, 39), (1, 40), (3, 42), (13, 0), (1, 40, "2")


def mon(level, sid=1, hp=100, name="Mon", species=None, moves=()):
    return PokemonStatus(slot=0, level=level, current_hp=hp, max_hp=100, status="healthy", species_id=sid, species_name=species or f"{name}{sid}",
                         nickname=f"{name}{sid}", move_names=list(moves), pp=[20] * len(moves))


def client(party, here=VR_1F, pos=(11, 18), ctx=GameContext.OVERWORLD, trainer=False):
    c = AgentClient.__new__(AgentClient)
    c.reader = NS(read_party=lambda: party, detect_context=lambda: ctx, read_current_map=lambda: here, read_player_pos=lambda: pos,
                  read_flag=lambda f: True, read_items_pocket=lambda: [], read_bag=lambda: {})
    c.mgba = NS(read32=lambda addr: Addr.BATTLE_TYPE_TRAINER if (addr == Addr.BATTLE_TYPE_FLAGS and trainer) else 0, read8=lambda addr: 0)
    c.nuzlocke = None
    return c


# ── distances ────────────────────────────────────────────────────────────────
def test_the_north_half_of_route_23_is_not_the_whole_route():
    """It read 195 tiles from 2F's pocket to the Plateau's Center (56 steps), so a flight beat the walk."""
    assert tiles_between(POCKET, PLATEAU_PC) < 80
    assert tiles_between(node_for(3, 42, 18, 31), PLATEAU_PC) < 50


# ── heals ────────────────────────────────────────────────────────────────────
def test_a_trip_for_route_23_ends_there_after_the_plateau_was_visited():
    c = client([mon(45)], here=ROUTE_23, pos=(18, 31))
    c._knows_move = lambda m: True
    c.reader.read_badges = lambda: (8, 0xFF)
    c._hideout_fight = lambda *a: None
    c._hideout_travel = lambda *a, **k: pytest.fail("walked on to the town")
    assert c._get_victory_road(to_route23=True, mode="flee", call="heal()") is None


@pytest.mark.parametrize("hp, waits", [(55, True), (49, False), (0, False)])
def test_a_scratch_is_no_reason_to_leave_the_cave(hp, waits):
    c = client([mon(45, 1, hp=hp, moves=["Tackle"]), mon(45, 2, moves=["Tackle"])])
    c._party_needs_heal = lambda: True
    c._dead_in_party = lambda: False
    c._field_heal = lambda **kw: []
    c._field_cure = lambda: []
    left = []
    c._escape_ahead = lambda d: ""
    c._plateau_center_nearer = lambda cave=None: False
    c._vr_back = lambda *a, **k: left.append(1) or "walking out"
    out = c._heal()
    assert ("worth leaving" in out) is waits and bool(left) is not waits


def test_the_leads_bag_heal_bar_is_the_one_go_to_refuses_at():
    party = [mon(45, 1, hp=55), mon(45, 2, hp=55)]
    c = client(party)
    c.reader.read_items_pocket = lambda: [(22, 3)]
    used = []

    def use(item):
        used.append(item)
        party[0].current_hp = 100
        return f"Used {item}."
    c._field_use_item = use
    assert c._field_heal(lead_below=0.6) == ["Super Potion"] and used == ["Super Potion"]      # the lead only: 55% is fine for the others


@pytest.mark.parametrize("why", ["out of PP", "poisoned"])
def test_an_empty_or_poisoned_pokemon_is_a_reason_to_heal(why):
    party = [mon(45, 1, moves=["Tackle"]), mon(45, 2, moves=["Tackle", "Growl"]), mon(45, 3, moves=["Teleport"])]
    c = client(party)
    assert c._cave_can_wait()                                                  # one that never had an attack is not "out"
    if why == "poisoned":
        party[1].status = "poisoned"
    else:
        party[1].pp = [0, 20]
    assert not c._cave_can_wait()


# ── no battle is fought for the model during grind() ─────────────────────────
def test_a_trainer_met_on_a_grinds_heal_trip_is_the_models():
    c = client([mon(45)], ctx=GameContext.IN_BATTLE, trainer=True)
    c._in_grind = True
    c._auto_fight = c._train_fight = lambda *a: pytest.fail("fought for the model")
    c._yield_encounter = lambda *a: "handed over"
    assert c._handle_travel_battle("Pokemon Center", mode="flee") == "handed over"


def test_a_failed_escape_during_grind_is_the_models_not_the_autopilots():
    c = client([mon(45)], ctx=GameContext.IN_BATTLE)
    c._in_grind = True
    c._wild_shiny = lambda: None
    c._protected_wild = lambda: False
    c._flee_battle = lambda: "Couldn't get away"
    c._hand_back_reason = lambda: ""
    c._auto_fight = lambda: pytest.fail("fought for the model")
    assert "escape failed" in c._handle_travel_battle("Pokemon Center", mode="flee")


# ── when a grind stops to heal ───────────────────────────────────────────────
def test_two_fainted_teammates_end_the_grind_for_a_heal():
    fit = [mon(50, 1, moves=["Tackle"]), mon(45, 2)]
    assert party_needs_restock(fit + [mon(45, 3, hp=0), mon(45, 4), mon(45, 5), mon(45, 6)]) == ""
    assert "2 Pokémon have fainted" in party_needs_restock(fit + [mon(45, 3, hp=0), mon(45, 4, hp=0), mon(45, 5), mon(45, 6)])


def test_a_hurt_trainee_gets_one_offer_of_a_potion_then_the_trip():
    c = client([mon(20, 1, hp=10), mon(45, 2)])
    c.reader.read_items_pocket = lambda: [(22, 1)]
    run, lag = {}, [(0, c.reader.read_party()[0])]
    offer = c._grind_potion_offer(run, lag, "grind()")
    assert "use_item('Super Potion', target='Mon1')" in offer and "call grind()" in offer
    assert c._grind_potion_offer(run, lag, "grind()") == ""                    # asked once: the next call goes to the Center
    assert c._grind_potion_offer({}, [(0, mon(20, 1, hp=0))], "grind()") == ""     # fainted: a potion does nothing
    c.reader.read_items_pocket = lambda: []
    assert c._grind_potion_offer({}, lag, "grind()") == ""                     # nothing to offer


# ── who finishes a training fight ────────────────────────────────────────────
def test_the_finisher_is_chosen_by_matchup_before_level():
    zapper = mon(45, 1, species="Raichu", moves=["Thunderbolt"])
    digger = mon(50, 2, species="Sandslash", moves=["Dig"])
    party = [mon(20, 3), zapper, digger]
    assert matchup_tier(zapper, ("GRD",)) == 3 and matchup_tier(digger, ("ELE",)) == 0
    assert pick_finisher(party, 0, foe_level=40) == 1                          # no types known: the lowest capable level
    assert pick_finisher(party, 0, foe_level=40, foe_types=("ROC", "GRD")) == 2


# ── the League's wall and the candies in the Bag ─────────────────────────────
def team(*levels):
    return [mon(lv, i, name=n) for i, (lv, n) in enumerate(zip(levels, ["Ace", "Bee", "Cee", "Dee", "Eee", "Eff"]), 1)]


def test_candies_that_close_the_gap_are_named_and_who_gets_them():
    party = team(51, 50, 45, 45, 45, 45)
    note = candy_note(NEEDS["elite_four"], party, {68: 6})
    assert "closes now" in note and "3× on Ace1 (L51 → L54)" in note and "1× on Cee3 (L45 → L46)" in note
    part = candy_note(NEEDS["elite_four"], party, {68: 3})
    assert "gap is 6 level-ups" in part and "3× on Ace1 meets the best-Pokémon bar" in part
    assert candy_note(NEEDS["elite_four"], party, {}) == "" and candy_note(NEEDS["elite_four"], team(60, 50, 50, 50, 50), {68: 3}) == ""
    assert "Rare Candies" in hard_wall("elite_four", party, bag={68: 3})


@pytest.mark.parametrize("visited", [True, False])
def test_near_a_visited_plateau_the_bags_potions_are_left_for_the_league(visited):
    """Run 20261231-185229 drank ¥43,000 of Hyper Potions and Revives on 2F's east side, a short walk from the Plateau's free Center, and met the Elite Four with none."""
    c = client([mon(45, 1, hp=10), mon(45, 2)], here=(1, 40), pos=(30, 12))
    c._party_needs_heal = lambda: True
    c._dead_in_party = lambda: False
    c.reader.read_flag = lambda f: visited
    drunk, walked = [], []
    c._field_heal = lambda **kw: drunk.append(1) or ["Hyper Potion"]
    c._field_cure = lambda: []
    c._escape_ahead = lambda d: ""
    c._plateau_center_nearer = lambda cave=None: True
    c._go_to = lambda *a, **k: walked.append(a[0]) or "a wild battle started"
    out = c._heal()
    assert (bool(drunk), walked) == ((False, ["map:13,0"]) if visited else (True, []))
    assert ("kept for the Elite Four" in out) is visited
