"""The move plan (knowledge.move_plan): TMs and tutors the party is missing that are within reach — synthetic parties, no emulator."""
from types import SimpleNamespace as NS

from knowledge import move_plan, readiness
from knowledge.tmhm import TMHM

RAICHU = 26
SLOWBRO_ISH = 80


def mon(species_id, name, moves, level=40, nickname=""):
    return NS(species_id=species_id, species_name=name, nickname=nickname, level=level, max_hp=100, move_names=list(moves), move_ids=[], types=None)


def sparkplug():
    return mon(RAICHU, "Raichu", ["Thunder Shock", "Quick Attack", "Slam", "Strength"], 48, "Sparkplug")


def test_a_raichu_without_thunderbolt_is_told_what_the_tm_costs():
    rows = move_plan.plan([sparkplug()], coins=1200)
    assert rows and rows[0].move == "Thunderbolt" and rows[0].source == "prize" and not rows[0].ready
    assert "TM24 costs 4000 coins" in rows[0].text and "2800 more" in rows[0].text
    assert "teach_move('TM24', pokemon='Raichu', forget='Thunder Shock')" in rows[0].text


def test_with_the_coins_it_is_ready_and_earns_a_readiness_nudge_that_is_stable_across_spins():
    a, b = move_plan.nudge([sparkplug()], coins=4000), move_plan.nudge([sparkplug()], coins=4200)
    assert a and "Thunderbolt" in a and a == b          # no changing coin count in the text: the observation must not churn on every spin


def test_no_coin_case_is_not_ready_and_says_how_to_get_one():
    row = move_plan.plan([sparkplug()], coins=None)[0]
    assert not row.ready and "quest('coin_case')" in row.text
    assert move_plan.nudge([sparkplug()], coins=None) == ""


def test_a_tm_already_in_the_case_is_left_to_the_bag_advice():
    assert move_plan.plan([sparkplug()], coins=9999, owned_labels=["TM24"])[0].move != "Thunderbolt"


def test_nothing_is_suggested_when_the_moveset_is_already_strong():
    strong = mon(RAICHU, "Raichu", ["Thunderbolt", "Thunder", "Quick Attack", "Strength"], 60)
    assert not [r for r in move_plan.plan([strong], coins=9999) if r.gain > 0 and r.move in ("Thunderbolt", "Shock Wave")]


def test_tutors_used_up_are_not_offered_again():
    party = [mon(143, "Snorlax", ["Rest", "Amnesia", "Curse", "Snore"])]
    names = {r.move for r in move_plan.plan(party, coins=0, limit=6)}
    done = {r.move for r in move_plan.plan(party, coins=0, tutors_done={"double_edge", "body_slam", "rock_slide", "seismic_toss"}, limit=6)}
    assert names and not ({"Double-Edge", "Body Slam", "Rock Slide"} & done)


def test_one_suggestion_per_pokemon_and_per_source():
    party = [sparkplug(), mon(RAICHU, "Raichu", ["Thunder Shock", "Growl", "Tackle", "Strength"], 40, "Second")]
    rows = move_plan.plan(party, coins=9999, limit=6)
    assert len({r.mon for r in rows}) == len(rows)
    assert sum(1 for r in rows if r.source == "prize" and "TM24" in r.text) <= 1      # one TM, one buyer


def test_gift_tms_are_in_the_item_table_with_their_flags():
    for iid in move_plan.GIFTS:
        assert iid in TMHM
    assert TMHM[289 + 28][1] == "Psychic" and TMHM[289 + 26][1] == "Return"


def test_readiness_carries_the_nudge_as_a_should_not_a_must():
    lead = sparkplug()
    lead.current_hp, lead.pp = lead.max_hp, [10, 10, 10, 10]
    needs = readiness.assess([lead], balls=10, potions=10, money=500, gyms_beaten=[0, 1, 2], move_nudge="move upgrade — X")
    assert any(n.text == "move upgrade — X" and n.level == "should" for n in needs)


def test_a_weak_move_in_a_free_slot_is_listed_but_never_nagged():
    sandshrew = mon(27, "Sandshrew", ["Scratch", "Sand-Attack", "Defense Curl"], 16, "Dusty Boot")
    rows = move_plan.plan([sandshrew], coins=4000, limit=6)
    assert rows and rows[0].value < move_plan.NUDGE_VALUE and rows[0].gain >= move_plan.NUDGE_GAIN     # a real gain on paper (Iron Tail, ~86) but not a strong move
    assert move_plan.nudge([sandshrew], coins=4000) == ""


def test_a_gift_tm_is_offered_as_one_call_that_fetches_and_teaches_it():
    """The note named Mr. Psychic's house and said "collect it", with no tool that could go there: a model run spent 93 of 94 steps looking for it."""
    wigglytuff = mon(40, "Wigglytuff", ["Water Pulse", "Double Slap", "Pound", "Fire Blast"], 69, "Balloony")
    elsewhere = [label for iid, (label, _move, _id) in TMHM.items() if iid not in move_plan.GIFTS]           # the Game Corner's TMs would outrank it
    row = next(r for r in move_plan.plan([wigglytuff], limit=6, tutors_done=set(move_plan.TUTORS), owned_labels=elsewhere) if r.source == "gift")
    assert "→ tutor(move='Psychic', pokemon='Wigglytuff', forget=" in row.text and "teach_move" not in row.text, row.text


def test_every_gift_has_a_giver_to_walk_to():
    assert set(move_plan.GIFT_NPCS) == set(move_plan.GIFTS)
    assert move_plan.gift_for("Psychic") == move_plan.gift_for("tm29") == 289 + 28 and move_plan.gift_for("Return") == 289 + 26
    assert move_plan.gift_for("Surf") is None
