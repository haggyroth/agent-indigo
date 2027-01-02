"""Regressions found in watched runs, replayed on the real ROM (see tests/live/README.md)."""
import json
import re

import pytest

from game.constants import Addr
from game.state import GameContext


def _go(live, destination, rounds=12, **extra):
    """go_to hands wild/trainer encounters to the model (#202): play them (auto-fight) and resume until it ends."""
    out = ""
    for _ in range(rounds):
        out = live.c._execute("go_to", json.dumps({"destination": destination, **extra}))
        if live.r.detect_context() != GameContext.IN_BATTLE or not ("appeared at" in out or "battle started" in out):
            break
        for _ in range(6):
            live.c._auto_fight()
            if live.r.detect_context() != GameContext.IN_BATTLE:
                break
    return out


def _quest(live, tool, rounds=10, **args):
    """Run a quest tool; wild Pokémon / trainers end the call (#203 follow-up), so play them and call it again."""
    out = ""
    for _ in range(rounds):
        live.heal_hp()                      # these tests are about the quest script, not about surviving the trainers
        out = live.c._execute(tool, json.dumps(args))
        if live.r.detect_context() != GameContext.IN_BATTLE or not ("appeared at" in out or "battle started" in out or "Automatic fighting stopped" in out):
            break
        live.fight_on()
    return out


def _grind(live, args, rounds=60):
    """Call grind; it hands each encounter to the model (#203), so play it (auto-fight with the active mon) and
    call again until the session ends."""
    out = ""
    for _ in range(rounds):
        out = live.c._execute("grind", json.dumps(args))
        if "forcing a replacement" in out:             # the model would switch_pokemon; the auto-sender stands in
            live.c._send_next_mon()
            continue
        if "Top it up with" in out:                    # grind() offers a potion for a hurt trainee; calling again as it is sends it to a Center
            continue
        if "still going" not in out and ("while grinding" not in out or live.r.detect_context() != GameContext.IN_BATTLE):
            break
        live.fight_on()                                     # play the encounter out (it may take several passes)
    return out


def test_grind_balance_never_spins_with_attacks_out_of_pp(live, monkeypatch):
    """Run #2: attacks at 0 PP → the old picker spammed Growl/Harden forever. Now: heals itself,
    switches, finishes — and returns (the watchdog would cut it off otherwise)."""
    from agent import budgets
    monkeypatch.setitem(budgets.BUDGETS, "grind", (60_000, 15_000))           # keep the test short
    live.load("threemon")
    live.patch_mon(0, [33, 45, 73, 22], [0, 40, 0, 0], level=19, exp=4575)   # attacks gone, L19
    live.patch_mon(2, [106, 81, 0, 0], [30, 40, 0, 0])                         # Harden-only trainee
    out = live.c._execute("grind", json.dumps({}))   # one call: it must end (heal, hand over, or time limit).
    assert "no progress" not in out, out          # a stall = the bug; a plain time limit is fine
    assert ("heal" in out or "time limit" in out or "Party balanced" in out or "Training progress" in out
            or "while grinding" in out), out


def test_watchdog_cuts_off_the_old_status_spam_bug(live, monkeypatch):
    """Re-introduce the original bug (status-move fallback, no heal): the watchdog must end the call."""
    import knowledge.party as kp
    from agent.lm_studio_client import AgentClient
    live.load("threemon")
    live.patch_mon(0, [33, 45, 73, 22], [0, 40, 0, 0], level=19, exp=4575)
    live.patch_mon(1, None, None, level=19, exp=6859)           # nobody lags → the Growl-only ace fights the grass itself
    live.patch_mon(2, None, None, level=19, exp=6859)
    live.heal_hp()

    def old_picker(names, pp, *a):
        base = Addr.BATTLE_MON0_SPECIES
        if live.m.read16(base) == 1:    # Bulbasaur is out: keep it standing with Growl to spare, so nothing advances whatever the RNG does (a faint would hand the fight to a mon that wins it)
            live.heal_hp()
            live.m.write16(base + 0x28, live.m.read16(base + 0x2C))
            live.m.write8(base + 0x25, 40)
        return next((n for n, p in zip(names, pp) if n and p > 0), None)
    monkeypatch.setattr(AgentClient, "_best_damaging_move", staticmethod(old_picker))
    monkeypatch.setattr(live.c, "_no_attack_turn", lambda: live.c._use_move("Growl"))
    monkeypatch.setattr(kp, "can_attack", lambda m: True)
    monkeypatch.setattr(kp, "attack_pp", lambda m: 99)
    assert live.wild_battle()

    def fight_forever(*_a):                        # grind() fights nothing itself any more: drive the autopilot under its frame budget, which is where the spin lived
        while True:
            live.c._auto_fight()
    monkeypatch.setattr(live.c, "_grind_inner", fight_forever)
    out = live.c._execute("grind", json.dumps({}))
    assert "was stopped" in out and "no progress" in out, out


def test_catch_vets_the_nickname_then_names_the_catch(live):
    live.load("threemon")
    assert live.wild_battle()
    foe = live.r.read_enemy_lead().species_name
    balls = live.c._ball_count()
    out = live.c._catch(foe + "1")
    assert out.startswith("No ball thrown") and live.c._ball_count() == balls      # refused, free
    for _ in range(10):
        live.set_foe_hp(1)
        out = live.c._catch("Mr. Zap!")
        if "Gotcha" in out:
            break
    assert "Gotcha" in out and "Mr. Zap!" in out, out
    assert any(p.nickname == "Mr. Zap!" for p in live.r.read_party())


def _catch_at(live, monkeypatch, offset, settle=None, nickname="Smokey J"):
    """Throw ONE ball at a 1-HP foe `offset` frames into the battle (the RNG moves with the frame, so each offset is a fixed outcome: 188 is a catch, 180 a ball that breaks free). `settle` = frames
    the catch loop waits per iteration after the throw instead of its usual idle wait: a quicker loop sees the wobble phase in more iterations."""
    live.load("threemon")
    assert live.wild_battle()
    live.set_foe_hp(1)
    live.m.tick(offset)
    if settle:
        real, calls = live.c._wait_idle, {"n": 0}

        def quick():
            calls["n"] += 1
            if calls["n"] <= 6:                                  # the bag + the throw: as usual
                return real()
            live.m.tick(settle)
        monkeypatch.setattr(live.c, "_wait_idle", quick)
    return live.c._catch(nickname)


def test_a_catch_that_wobbles_for_many_iterations_is_not_called_broke_free(live, monkeypatch):
    """The watched Gastly catch (2026-12-01): the loop gave up at 10 iterations on the turn-1 action value the controller shows WHILE the ball wobbles (7 at the usual pace, 9-10 a little
    quicker), returned 'It broke free!', and the next tool's A presses answered 'Give a nickname?' Yes and typed AAAAAAAA. Only a long run at the real menu is a verdict now."""
    out = _catch_at(live, monkeypatch, 188, settle=1)
    assert "Gotcha" in out and "Smokey J" in out, out
    assert any(p.nickname == "Smokey J" for p in live.r.read_party())


def test_a_ball_that_really_broke_free_still_says_so_and_leaves_the_battle_usable(live, monkeypatch):
    from game.constants import Addr
    out = _catch_at(live, monkeypatch, 180, settle=1)
    assert out.startswith("It broke free"), out
    assert live.r.detect_context() == GameContext.IN_BATTLE and live.m.read8(Addr.BATTLE_OUTCOME) == 0
    assert live.m.read32(Addr.BATTLE_CTRL_FUNC) in (Addr.CTRL_CHOOSE_ACTION, Addr.CTRL_CHOOSE_ACTION_ALT)       # back at the menu: use_move works


def test_naming_screen_page_comes_from_the_game_and_a_mixed_case_name_types(live, monkeypatch):
    """The keyboard page is read from the game's own struct (NAMING_PAGE), not counted: a mixed-case, spaced nickname crosses UPPER <-> lower
    pages and must land exactly; the page values the RAM read returned include both letter pages."""
    from game.naming import NamingDriver
    seen = []
    orig = NamingDriver.current_page

    def spy(self):
        page = orig(self)
        seen.append((self.m.read8(Addr.NAMING_PAGE), page))
        return page
    monkeypatch.setattr(NamingDriver, "current_page", spy)
    live.load("threemon")
    assert live.wild_battle()
    out = ""
    for _ in range(10):
        live.set_foe_hp(1)
        out = live.c._catch("Zap Daddy")
        if "Gotcha" in out:
            break
    assert "Gotcha" in out and "Named it 'Zap Daddy'" in out, out
    assert any(p.nickname == "Zap Daddy" for p in live.r.read_party())
    assert {1, 2} <= {ram for ram, _p in seen}, seen                       # the RAM read saw the UPPER and the lower page
    assert all({1: 0, 2: 1, 0: 2}[ram] == page for ram, page in seen if ram in (0, 1, 2)), seen


def test_broke_free_ball_returns_without_a_long_menu_wait(live):
    live.load("threemon")
    assert live.wild_battle()
    taps = {"B": 0}
    orig = live.m.tap

    def tap(b):
        taps[b] = taps.get(b, 0) + 1
        return orig(b)
    live.m.tap = tap
    try:
        for _ in range(8):
            if live.r.detect_context() != GameContext.IN_BATTLE:
                break
            live.set_foe_hp(live.m.read16(0x02023BE4 + 0x58 + 0x2C))      # full HP: likely to break free
            taps["B"] = 0
            out = live.c._catch("Wiggles")
            if "broke free" in out:
                assert taps["B"] < 60, f"waited through {taps['B']} B presses at the menu"
                return
    finally:
        live.m.tap = orig
    # every throw succeeded or the foe fled: nothing to assert about the break-free path


def test_disabled_move_is_refused_without_pressing_anything(live):
    live.load("disabled")
    if live.r.detect_context() != GameContext.IN_BATTLE:
        import pytest
        pytest.skip("fixture is not mid-battle")
    out = live.c._use_move("Tackle")
    assert "DISABLED" in out or "refused" in out, out


def test_unknown_move_refusal_names_who_is_out_and_who_has_the_move(live):
    """Watched run (DeepSeek): a trainer battle began mid-heal() and the model used its last fighter's Vine Whip on the Pokémon that LEADS (15 refusals in one run). The refusal must say who is on
    the field and which benched teammate knows the move; the hand-off message must name the lead and its moves."""
    live.load("threemon")
    c = live.c
    party = live.r.read_party()
    lead = party[0]
    mate = next((p for p in party[1:] if p.current_hp > 0 and any(m and m not in lead.move_names for m in p.move_names)), None)
    assert mate is not None
    move = next(m for m in mate.move_names if m and m not in lead.move_names)
    out = c._use_move(move)                                           # outdoors: the lead's moves are read from the party
    assert "is not a known move for the active Pokémon" in out and "bench" in out and f"switch_pokemon('{mate.nickname or mate.species_name}')" in out, out
    note = c._lead_note()
    assert lead.species_name.lower() in note.lower() and "moves:" in note and f"L{lead.level}" in note, note


def test_catching_with_a_full_party_reports_the_box(live):
    from game.constants import Addr
    live.load("threemon")
    for slot in (3, 4, 5):                                   # clone the last mon up to a full party
        for i in range(100):
            live.m.write8(Addr.PARTY_DATA + 100 * slot + i, live.m.read8(Addr.PARTY_DATA + 200 + i))
    live.m.write8(0x02024284 - 4, 6)
    live.heal_hp()
    assert live.wild_battle()
    for _ in range(10):
        live.set_foe_hp(1)
        out = live.c._catch("Box Buddy")
        if "Gotcha" in out:
            break
    assert "PC box" in out, out
    assert len(live.r.read_party()) == 6 and live.r.detect_context() == GameContext.OVERWORLD


def test_get_ss_ticket_then_cross_cerulean_to_vermilion(live):
    """Bill's quest end to end (post-Misty fixture), then the Underground Path to Vermilion — covers the
    Saffron-shell routing fix and the directional stairs probe."""
    live.load("post_misty")
    out = _quest(live, "quest", rounds=30, name="ss_ticket")
    assert "Got the SS Ticket" in out or "already have" in out, out
    assert live.c._has_ss_ticket()
    for _ in range(6):
        out = _go(live, "Vermilion City")
        if live.r.read_current_map() == (3, 5):
            break
        if "heal" in out or "Lost" in out:      # a Route 5/6 trainer beat us, or the fights used up the PP: top up and retry
            for i, p in enumerate(live.r.read_party()):
                live.patch_mon(i, None, [20 if m else 0 for m in p.move_ids])
            live.heal_hp()
    assert live.r.read_current_map() == (3, 5), out


def test_get_cut_then_enter_the_vermilion_gym_and_open_the_locks(live):
    """S.S. Anne → Captain → HM01 → teach Cut → go_to Gym cuts the door tree → trash-can switches read from
    memory open the electric locks."""
    live.load("vermilion")
    live.c.ltm.data["gyms_beaten"] = ["Brock", "Misty"]
    out = _quest(live, "quest", name="cut", auto_trainers=True)
    assert "Got HM01" in out or "already knows Cut" in out, out
    assert live.c._knows_cut()
    for _ in range(6):
        _go(live, "Gym", force=True)
        if live.r.read_current_map() == (9, 6):
            break
    assert live.r.read_current_map() == (9, 6)
    # The game rolls the two switch cans from the RNG on map load, so which cans (and whether a gym trainer stands on
    # an approach tile) depends on how many frames the earlier steps took. Pin them to a pair known to be reachable.
    sb1 = live.m.read32(Addr.SAVEBLOCK1_PTR)
    live.m.write16(sb1 + Addr.VARS_OFFSET, 14)
    live.m.write16(sb1 + Addr.VARS_OFFSET + 2, 9)
    res = live.c._solve_vermilion_switches()
    assert res.startswith("Both") or "already open" in res or live.r.read_flag(0x264), res
    assert live.r.read_flag(0x264)


def test_reorder_party_and_set_lead_drive_the_party_menu(live):
    live.load("threemon")
    out = live.c._execute("reorder_party", json.dumps({"first": "1", "second": "3"}))
    assert out.startswith("Swapped"), out
    assert [p.species_name for p in live.r.read_party()][0] == "Caterpie"
    out = live.c._execute("reorder_party", json.dumps({"first": "Pikachu"}))
    assert out.startswith("Swapped") and live.r.read_party()[0].species_name == "Pikachu", out
    assert live.r.detect_context() == GameContext.OVERWORLD


def test_first_arrival_in_a_town_heals_at_its_center_once(live):
    live.load("post_misty")
    live.c.ltm.data["pc_visited"] = []
    out = _go(live, "Cerulean City")
    assert out.startswith("Arrived"), out
    assert live.c.ltm.data["pc_visited"] == ["3,3"]


def test_grind_points_out_a_worthwhile_wild_pokemon_and_leaves_the_catch_to_the_model(live, monkeypatch):
    import knowledge.catch_policy as cp
    monkeypatch.setattr(cp, "evaluate", lambda party, sid, lvl, max_team=6, dex_owned=None, wanted=None, stored=None: cp.Verdict(True, "test", 0))
    live.load("threemon")
    balls = live.c._ball_count()
    out = ""
    for _ in range(12):                      # the forest's species vary; a duplicate of one we own is never "worth a ball"
        out = live.c._execute("grind", json.dumps({"level": 13}))       # room for the trainer's exp: a target already met ends the grind
        if "Worth a ball" in out:
            break
        if "TRAINER battle" in out:
            live.c._auto_fight()                 # pacing walks the forest now, so a Bug Catcher can spot us: fight, then grind on
        else:
            live.c._flee_battle()
    assert "Worth a ball" in out and "while grinding" in out, out
    assert live.r.detect_context() == GameContext.IN_BATTLE and live.c._ball_count() == balls
    live.set_foe_hp(2)                       # the model would weaken it first
    caught = ""
    for _ in range(6):                       # a ball can break free
        caught = live.c._execute("catch", json.dumps({"nickname": "Testy"}))
        if "Gotcha" in caught:
            break
    assert "Gotcha" in caught, caught


def test_leaving_the_cerulean_mart_toward_the_north_does_not_loop_through_the_door(live):
    """Run 20261114-101556: from inside the Mart, go_to a northern route walked out, picked an unreachable
    north-edge tile in another region, then 'stepped off the edge' back through the Mart door — forever."""
    live.load("post_misty")
    live.c.ltm.data["gyms_beaten"] = ["Brock"]
    assert _go(live, "Mart").startswith("Arrived")
    out = _go(live, "Route 24")
    assert out.startswith("Arrived") and live.r.read_current_map() == (3, 43), out


def test_level_up_prompt_can_forget_any_slot(live):
    """The old driver could only forget slot 0 and declined everything else (SolarBeam / Razor Leaf refused)."""
    live.load("delete_box")
    for slot, expect in ((2, ["Tackle", "Growl", "Vine Whip", "Scratch"]), (3, ["Tackle", "Growl", "Leech Seed", "Vine Whip"])):
        live.m.load_state_file(str(live.dir / "delete_box.ss1"))
        live.m.tick(10)
        assert live.c._accept_forget_slot(slot)
        assert live.r.read_party()[0].move_names == expect


def _pikachu_about_to_level(live, slot, **kw):
    """Stage: a L10 Pikachu one Exp short of L11, where it is offered Quick Attack (98); the policy puts it over Growl, never over Thunderbolt."""
    from knowledge.growth import exp_for_level
    from knowledge.growth_data import GROWTH_RATE
    live.patch_mon(slot, moves=[85, 45, 39, 86], pps=[15, 20, 20, 20], level=10, exp=exp_for_level(GROWTH_RATE.get(25, 0), 11) - 1, species=25, **kw)


def _knock_out_the_wild_one(live, move):
    out = ""
    for _ in range(6):                       # a move can miss
        if live.r.detect_context() != GameContext.IN_BATTLE:
            break
        live.set_foe_hp(1)
        out += live.c._use_move(move)
    live.c._advance_to_control(tries=30)
    return out


@pytest.mark.parametrize("lead_moves", [[33, 22, 75, 45], [45, 22, 75, 33], [33, 45, 0, 0]], ids=["lead_weakest_last", "lead_weakest_first", "lead_has_two_moves"])
def test_a_switched_in_pokemons_new_move_is_judged_by_its_own_moves(live, lead_moves):
    """The driver read the LEAD's moves for every prompt: with [Growl, …] in front, a switched-in Pikachu lost Thunderbolt (its slot 1) for Quick Attack; with a two-move lead the
    prompt was not seen at all and the A presses meant for text answered it."""
    live.load("threemon")
    live.patch_mon(0, moves=lead_moves, pps=[20 if mv else 0 for mv in lead_moves])
    _pikachu_about_to_level(live, 1)
    live.boost_party(hp=120, stat=60)
    lead = live.r.read_party()[0].move_names
    assert live.wild_battle()
    live.c._advance_dialog()
    live.c._switch_pokemon("2")
    live.c._advance_dialog()
    out = _knock_out_the_wild_one(live, "Thunderbolt")
    party = live.r.read_party()
    assert party[1].level == 11 and party[1].move_names == ["Thunderbolt", "Quick Attack", "Tail Whip", "Thunder Wave"], (out, party[1].move_names)
    assert "learned Quick Attack (forgot Growl)" in out and party[0].move_names == lead, out


def test_an_exp_share_holder_on_the_bench_learns_by_its_own_moves(live):
    live.load("threemon")
    live.patch_mon(0, moves=[45, 22, 75, 33], pps=[20] * 4)
    _pikachu_about_to_level(live, 1, item=182)                  # Exp. Share: it levels without ever being sent out
    live.boost_party(hp=120, stat=60)
    assert live.wild_battle()
    live.c._advance_dialog()
    out = _knock_out_the_wild_one(live, "Vine Whip")
    party = live.r.read_party()
    assert party[1].level == 11 and party[1].move_names == ["Thunderbolt", "Quick Attack", "Tail Whip", "Thunder Wave"], (out, party[1].move_names)
    assert party[0].move_names == ["Growl", "Vine Whip", "Razor Leaf", "Tackle"], out


def test_two_pokemon_offered_the_same_move_after_one_ko_each_get_their_own_answer(live):
    """Same move id twice in a row: the second offer must not be taken for the first one lingering."""
    live.load("threemon")
    _pikachu_about_to_level(live, 0)
    _pikachu_about_to_level(live, 1, item=182)
    live.patch_mon(1, moves=[85, 86, 45, 39], pps=[15, 20, 20, 20])                                    # its Growl is in another slot
    live.boost_party(hp=120, stat=60)
    assert live.wild_battle()
    live.c._advance_dialog()
    out = _knock_out_the_wild_one(live, "Thunderbolt")
    party = live.r.read_party()
    assert party[0].move_names == ["Thunderbolt", "Quick Attack", "Tail Whip", "Thunder Wave"], (out, party[0].move_names)
    assert party[1].move_names == ["Thunderbolt", "Thunder Wave", "Quick Attack", "Tail Whip"], (out, party[1].move_names)


def test_balance_training_keeps_the_ace_from_stealing_xp(live, monkeypatch):
    from agent import budgets
    from knowledge.party import travel_lead
    monkeypatch.setitem(budgets.BUDGETS, "grind", (90_000, 15_000))
    live.load("threemon")
    # L14 (not 19): the floor is 7 levels under it, which the Viridian Forest wilds (L3-6) can actually train a L5 to — grass on
    # Routes 3/4 would train faster but sits behind Brock's gate for this badge-less fixture.
    live.patch_mon(0, [33, 45, 73, 22], [35, 40, 10, 25], level=14, exp=1612)
    out = _grind(live, {"catch": False}, rounds=120)
    party = live.r.read_party()
    ace = next(p for p in party if p.species_name == "Bulbasaur")
    assert ace.level == 14, (out, [(p.species_name, p.level, p.current_hp) for p in party])                 # the ace did not steal the XP
    assert travel_lead(party) == 0, [(p.species_name, p.level, p.current_hp) for p in party]              # …and the travel lead is in front: a trainee, unless both ended the session hurt
    assert max(p.level for p in party if p is not ace) > 5, out                                            # the trainees actually levelled


def _pc(live, tool, **args):
    """Call a pc_* tool; if go_to handed us a wild encounter on the way to the Center (#202), flee and resume."""
    out = ""
    if tool.startswith("pc_"):                                       # pc_deposit(pokemon=…) → pc(action="deposit", pokemon=…)
        args = {"action": tool[3:], **({"pokemon": args.pop("party_pokemon")} if "party_pokemon" in args else {}), **args}
        tool = "pc"
    for _ in range(12):
        out = live.c._execute(tool, json.dumps(args))
        if "appeared at" not in out or live.r.detect_context() != GameContext.IN_BATTLE:
            break
        live.c._flee_battle()
    return out


def test_pc_deposit_list_and_withdraw_through_the_real_menus(live):
    live.load("threemon")
    out = _pc(live, "pc_deposit", pokemon="Pikachu")
    assert out.startswith("Deposited") and len(live.r.read_party()) == 2, out
    assert live.r.detect_context() == GameContext.OVERWORLD
    assert "Pikachu" in live.c._execute("pc", json.dumps({"action": "list"}))
    out = live.c._execute("pc", json.dumps({"action": "withdraw", "pokemon": "pikachu"}))
    assert out.startswith("Withdrew") and len(live.r.read_party()) == 3, out
    assert live.r.read_boxes() == []


def test_pc_withdraw_from_another_box_and_grid_slot(live):
    live.load("threemon")
    assert _pc(live, "pc_deposit", pokemon="Caterpie").startswith("Deposited")
    base = live.r._storage_ptr()
    src, dst = base + 4, base + 4 + (1 * 30 + 14) * 80          # box 1 slot 0 → box 2 slot 14 (col 2, row 2)
    for i in range(80):
        live.m.write8(dst + i, live.m.read8(src + i))
        live.m.write8(src + i, 0)
    out = live.c._execute("pc", json.dumps({"action": "withdraw", "pokemon": "2:14"}))
    assert out.startswith("Withdrew") and live.r.read_current_box() == 1, out
    assert [p.species_name for p in live.r.read_party()][-1] == "Caterpie"


def test_tagged_out_trainee_shares_the_xp_and_is_never_swapped_back(live, monkeypatch):
    """Watched run: the trainee led, the ace was switched in, then the loop switched the trainee BACK in and
    it was knocked out for no XP. Now: trainee leads, tags out on turn one, the ace finishes; the trainee
    gains experience and keeps its HP."""
    live.load("threemon")
    live.patch_mon(0, [33, 45, 73, 22], [35, 40, 10, 25], level=40, exp=56660)       # Bulbasaur L40: the ace
    live.patch_mon(1, None, None, level=3, exp=27)
    live.patch_mon(2, None, None, level=3, exp=27)
    live.heal_hp()
    assert live.c._lead_trainee(live.r.read_party()[1])                                # a L3 leads
    lead = live.r.read_party()[0]
    sig = (lead.species_id, lead.max_hp)
    exp0 = live.read_exp(0)
    switches = []
    orig = live.c._switch_pokemon
    monkeypatch.setattr(live.c, "_switch_pokemon", lambda t, *a, **k: (switches.append(t), orig(t, *a, **k))[1])
    # a foe above the trainee's level+2 is guaranteed to be "tough" for a L3 → expect a turn-one tag-out
    assert live.wild_battle(), "no wild battle found"
    hp0 = live.r.read_party()[0].current_hp
    live.c._train_fight(sig)
    assert len(switches) <= 1, switches                                                # one tag-out, no swap back
    assert live.read_exp(0) > exp0 or live.r.read_party()[0].level > 3                # the trainee got XP
    if switches:
        assert live.r.read_party()[0].current_hp >= hp0 - 1                            # …without being hurt


def test_go_to_hands_a_worthwhile_wild_pokemon_to_the_model_instead_of_fleeing(live, monkeypatch):
    """The team stalled at four because go_to fled everything; now the model is told it is worth a ball (#202)."""
    import knowledge.catch_policy as cp
    monkeypatch.setattr(cp, "evaluate", lambda party, sid, lvl, max_team=6, dex_owned=None, wanted=None, stored=None: cp.Verdict(True, "test", 0))
    live.load("threemon")
    balls = live.c._ball_count()
    assert live.wild_battle(), "no wild battle found"
    stop = live.c._handle_travel_battle("somewhere", mode="yield")
    assert stop and "appeared at" in stop and live.c._ball_count() == balls
    assert live.r.detect_context() == GameContext.IN_BATTLE


def _copy_boxmon(live, src, dst):
    base = live.r._storage_ptr() + 4
    for i in range(80):
        live.m.write8(base + dst * 80 + i, live.m.read8(base + src * 80 + i))


def test_deposit_into_a_full_box_goes_to_the_next_box(live):
    """#206: the displayed box is full (30/30) — the old code pressed A three times and the game refused."""
    live.load("threemon")
    assert _pc(live, "pc_deposit", pokemon="Pikachu").startswith("Deposited")
    for slot in range(1, 30):                              # fill box 1 with copies of that Pokémon
        _copy_boxmon(live, 0, slot)
    assert len(live.r.read_boxes()) == 30
    out = _pc(live, "pc_deposit", pokemon="Caterpie")
    assert out.startswith("Deposited") and "Box 2" in out and "earlier boxes are full" in out, out
    assert [m["species_name"] for m in live.r.read_boxes() if m["box"] == 1] == ["Caterpie"]
    assert len(live.r.read_party()) == 1


def test_swap_with_duplicates_resolves_the_exact_slot(live):
    """#206: a name matching several boxed Pokémon is listed, never guessed; box:slot swaps the right one."""
    live.load("threemon")
    assert _pc(live, "pc_deposit", pokemon="Pikachu").startswith("Deposited")
    _copy_boxmon(live, 0, 30 + 14)                         # a second Pikachu in box 2, slot 14
    amb = _pc(live, "pc_swap", party_pokemon="Caterpie", box_pokemon="pikachu")
    assert "2 Pokémon match" in amb and "Nothing was deposited" in amb and len(live.r.read_party()) == 2
    out = _pc(live, "pc_swap", party_pokemon="Caterpie", box_pokemon="2:14")
    assert out.startswith("Deposited") and "Withdrew" in out, out
    names = sorted(p.species_name for p in live.r.read_party())
    assert names == ["Bulbasaur", "Pikachu"], names


def test_thunder_stone_evolves_pikachu_and_rare_candy_levels_a_named_target(live):
    """#205: stones and Rare Candy through the real Bag → party screen flow (evolution scene driven with A)."""
    live.load("threemon")
    live.give_item(96, 1)                                  # Thunder Stone
    live.give_item(68, 2)                                  # Rare Candy
    refused = live.c._execute("use_item", json.dumps({"item": "Rare Candy"}))
    assert "Say who gets" in refused, refused
    lv0 = next(p for p in live.r.read_party() if p.species_name == "Caterpie").level
    out = live.c._execute("use_item", json.dumps({"item": "Rare Candy", "target": "Caterpie"}))
    assert f"L{lv0}→L{lv0 + 1}" in out, out
    out = live.c._execute("use_item", json.dumps({"item": "Thunder Stone"}))
    assert "evolved into Raichu" in out, out
    names = [p.species_name for p in live.r.read_party()]
    assert "Raichu" in names and "Pikachu" not in names
    assert live.r.detect_context() == GameContext.OVERWORLD
    assert dict(live.r.read_items_pocket()).get(96, 0) == 0 and dict(live.r.read_items_pocket()).get(68) == 1


def test_decoded_ivs_evs_and_nature_reproduce_the_games_own_stats(live):
    """#208 golden check: base stats + decoded IVs / EVs / nature + the Gen III formula must equal the stats the game
    stored in each party Pokémon — a mismatch anywhere (bit layout, nature table, formula) fails this."""
    from knowledge.mon_quality import projected_stats
    live.load("threemon")
    checked = 0
    for p in live.r.read_party():
        assert len(p.ivs) == 6 and len(p.evs) == 6 and len(p.stats) == 6, p
        assert all(0 <= v <= 31 for v in p.ivs) and all(0 <= v <= 255 for v in p.evs)
        assert projected_stats(p.species_id, p.ivs, p.evs, p.personality, p.level) == p.stats, (
            p.species_name, p.level, p.ivs, p.evs, p.personality % 25, p.stats)
        checked += 1
    assert checked >= 3


def test_inspect_pokemon_and_the_catch_report_use_the_real_ivs(live):
    """#208: inspect_pokemon on a party member and a PC mon; a fresh catch reports its quality after the fact."""
    live.load("threemon")
    out = live.c._execute("inspect_pokemon", json.dumps({"pokemon": "Bulbasaur"}))
    assert "Bulbasaur L" in out and "IV" in out and "Stats: HP" in out and "Hidden Power would be" in out, out
    assert "Compared with your team" in out
    assert "Can't find" in live.c._execute("inspect_pokemon", json.dumps({"pokemon": "Mew"}))
    assert live.wild_battle(), "no wild battle found"
    got = ""
    for _ in range(3):                                                               # the fixture has 3 Poké Balls; the foe is kept at 1 HP so each throw is ~96% to catch
        live.set_foe_hp(1)
        got = live.c._execute("catch", json.dumps({"nickname": "Judge"}))
        if "Gotcha" in got:
            break
    assert "Gotcha" in got and "Quality: " in got, got
    assert live.c._execute("pc", json.dumps({"action": "list", "detail": True})) is not None


def test_escape_rope_leaves_the_forest_the_threemon_fixture_stands_in(live):
    live.load("threemon")
    assert live.r.read_current_map() == (1, 0)                       # Viridian Forest — allow_escaping
    live.give_item(85, 2)                                            # Escape Rope
    out = live.c._execute("use_item", json.dumps({"item": "Escape Rope"}))
    assert out.startswith("Used Escape Rope (1 left): now in Route 2"), out
    assert live.r.read_current_map() != (1, 0) and live.r.detect_context() == GameContext.OVERWORLD
    again = live.c._execute("use_item", json.dumps({"item": "Escape Rope"}))          # outdoors now: refused, not consumed
    assert "only works inside a cave" in again and dict(live.r.read_items_pocket()).get(85) == 1, again


def test_dig_in_the_forest_then_teleport_outdoors(live):
    """Dig and Teleport through the real party sub-menu → 'return to …?' prompt, each confirmed by the map changing."""
    live.load("threemon")
    live.patch_mon(0, moves=[33, 91, 100, 0], pps=[35, 10, 20, 0])
    out = live.c._execute("use_hm", json.dumps({"move": "Dig"}))
    assert out.startswith("Used Dig: now in Route 2"), out
    assert "only works inside a cave" in live.c._execute("use_hm", json.dumps({"move": "Dig"}))
    here = live.r.read_current_map()
    out = live.c._execute("use_hm", json.dumps({"move": "Teleport"}))
    assert out.startswith("Used Teleport: now in") and live.r.read_current_map() != here, out
    assert live.r.detect_context() == GameContext.OVERWORLD


def test_give_item_equips_swaps_and_x_items_work_in_battle(live):
    """#215: held items through Bag → GIVE → party screen (incl. the 'already holding' swap prompt) and an X item in battle."""
    live.load("threemon")
    live.give_item(182, 1)                                   # Exp. Share
    live.give_item(200, 1)                                   # Leftovers
    out = live.c._execute("give_item", json.dumps({"item": "Exp. Share", "pokemon": "Caterpie"}))
    assert out.lower() == "caterpie now holds exp. share (the holder gets half the exp. of a battle even if it never fought).", out
    held = {p.species_name: p.held_item for p in live.r.read_party()}
    assert held["Caterpie"] == 182 and held["Bulbasaur"] == 0
    out = live.c._execute("give_item", json.dumps({"item": "Leftovers", "pokemon": "Caterpie"}))   # swap
    assert "now holds Leftovers" in out and "Exp. Share went back to the Bag" in out, out
    bag = dict(live.r.read_items_pocket())
    assert bag.get(182) == 1 and bag.get(200, 0) == 0
    assert "already holding" in live.c._execute("give_item", json.dumps({"item": "Leftovers", "pokemon": "Caterpie"}))
    assert "Give it to whom" in live.c._execute("give_item", json.dumps({"item": "Exp. Share", "pokemon": ""}))
    assert live.r.detect_context() == GameContext.OVERWORLD

    live.give_item(75, 2)                                    # X Attack
    assert live.wild_battle()
    out = live.c._execute("use_item", json.dumps({"item": "X Attack"}))
    assert out.startswith("Used X Attack — +1 Attack stage"), out
    assert dict(live.r.read_items_pocket()).get(75) == 1


def test_quest_lists_progress_and_refuses_what_is_blocked(live):
    live.load("threemon")
    out = live.c._execute("quest", "{}")
    assert out.startswith("Story, start to Elite Four") and "ss_ticket" in out and "cut" in out, out
    assert "needs quest('ss_ticket') first" in live.c._execute("quest", json.dumps({"name": "cut"})) or "already" in out


def _fly_to_celadon(live):
    """Stage: Fly (Thunder Badge + visited flag) from the Vermilion fixture to Celadon City."""
    live.load("vermilion")
    live.patch_mon(0, moves=[33, 19, 0, 0], pps=[35, 15, 0, 0])
    live.set_badges(0b111)                                   # Boulder, Cascade, Thunder
    live.set_flag(0x896)                                     # Celadon visited
    out = live.c._execute("fly_to", json.dumps({"town": "Celadon"}))
    assert live.r.read_current_map() == (3, 6), out


def test_shop_item_buys_a_tm_at_the_celadon_dept_store(live):
    """#215: shop(item='TM28') flies nowhere — it walks Celadon City → Dept. Store 2F, stands across the counter from the TM clerk
    and buys; too little money is refused up front; an item nobody sells is explained."""
    _fly_to_celadon(live)
    live.set_money(1500)
    assert "costs ¥2000 and you have ¥1500" in live.c._execute("shop", json.dumps({"item": "TM28"}))
    assert "No clerk sells 'Masterball'" in live.c._execute("shop", json.dumps({"item": "Masterball"}))
    live.set_money(5000)
    had = dict(live.r.read_tmhm_pocket()).get(316, 0)
    out = ""
    for _ in range(8):
        out = live.c._execute("shop", json.dumps({"item": "TM28"}))
        if out.startswith("Bought") or live.r.detect_context() != GameContext.OVERWORLD:
            break
    assert out.startswith("Bought 1× TM28 Dig (¥2000)"), out
    assert dict(live.r.read_tmhm_pocket()).get(316) == had + 1 and live.r.read_money() == 3000
    assert live.r.read_current_map() == (10, 1) and live.r.detect_context() == GameContext.OVERWORLD
    # the other clerk on the same floor (the Items counter two tiles away) sells ordinary goods: quantity and the right clerk
    reps = dict(live.r.read_items_pocket()).get(83, 0)
    out = live.c._execute("shop", json.dumps({"item": "Super Repel", "quantity": 2}))
    assert out.startswith("Bought 2× Super Repel (¥1000)"), out
    assert dict(live.r.read_items_pocket()).get(83) == reps + 2 and live.r.read_money() == 2000


def test_save_game_writes_a_real_save_and_records_it(live):
    """#215: Start → Save → YES → YES (overwrite), confirmed by gSaveCounter rising; ltm remembers badges/battles at the save."""
    live.load("threemon")
    assert live.c._execute("save_game", "{}") .startswith("Saved the game (save #")
    n1 = live.m.read32(Addr.SAVE_COUNTER)
    out = live.c._execute("save_game", "{}")
    assert live.m.read32(Addr.SAVE_COUNTER) == n1 + 1 and out.startswith(f"Saved the game (save #{n1 + 1})"), out
    assert live.r.detect_context() == GameContext.OVERWORLD
    assert live.c.ltm.data["saved_badges"] == live.c.ltm.data["badges_earned"]
    assert live.wild_battle()
    assert "Save from the free overworld" in live.c._execute("save_game", "{}")
    assert live.m.read32(Addr.SAVE_COUNTER) == n1 + 1                       # and nothing was written in the battle


def _fly_to_fuchsia(live):
    live.load("vermilion")
    live.patch_mon(0, moves=[33, 19, 0, 0], pps=[35, 15, 0, 0])
    live.set_badges(0b111)
    live.set_flag(0x897)                                     # Fuchsia visited
    out = live.c._execute("fly_to", json.dumps({"town": "Fuchsia"}))
    assert live.r.read_current_map() == (3, 7), out


def _into_the_safari_zone(live, money=5000):
    """Stage: pay the entrance fee by hand (walk onto a trigger tile and say YES) — the quest driver does this itself."""
    _fly_to_fuchsia(live)
    live.set_money(money)
    live.c._execute("go_to", json.dumps({"destination": "Safari Zone Entrance"}))
    live.c._walk_to(4, 3)
    for _ in range(8):
        live.m.tick(120)
        live.c._advance_to_control(tries=20)
        if live.r.read_current_map() == (1, 63):
            break
    assert live.r.read_current_map() == (1, 63), live.r.read_current_map()


def _safari_encounter(live, tries=500):
    g = live.c._nearest_grass()
    live.c._walk_to(*g)
    for _ in range(tries):
        if live.c._wander_step():
            live.m.tick(200)
            return True
    return False


def test_safari_battle_menu_ball_bait_rock_run(live):
    """#215: a Safari battle has its own menu and tool list; safari(action) drives BALL / BAIT / GO NEAR / RUN."""
    from agent.tools import SAFARI_CONTEXT, tools_for
    _into_the_safari_zone(live)
    assert live.m.read8(Addr.SAFARI_BALLS) == 30 and live.m.read16(Addr.SAFARI_STEPS) > 500
    assert "SAFARI ZONE:" in _observation(live, False)
    assert _safari_encounter(live) and live.c._in_safari_battle()
    assert live.c._tool_context() == SAFARI_CONTEXT
    assert {t["function"]["name"] for t in tools_for(live.c._tool_context())} == {
        "safari", "inspect_pokemon", "team_report", "press_button", "advance_dialog", "answer_prompt", "close_menus"}
    live.m.tick(120)
    obs = _observation(live, True)
    assert "SAFARI battle:" in obs and "Safari Balls" in obs and "safari('ball'" in obs, obs
    assert "no longer" not in live.c._execute("safari", json.dumps({"action": "wave"})) and "one of: ball" in live.c._execute(
        "safari", json.dumps({"action": "wave"}))
    out = live.c._execute("safari", json.dumps({"action": "bait"}))
    assert ("threw bait" in out and "LESS likely to flee" in out) or "ran away" in out, out
    if live.c._in_safari_battle():
        out = live.c._execute("safari", json.dumps({"action": "rock"}))
        assert ("threw a rock" in out) or "ran away" in out, out
    if live.c._in_safari_battle():
        before = live.m.read8(Addr.SAFARI_BALLS)
        out = live.c._execute("safari", json.dumps({"action": "ball"}))
        assert live.m.read8(Addr.SAFARI_BALLS) == before - 1, out
        assert "Gotcha" in out or "broke free" in out, out
    if live.c._in_safari_battle():
        out = live.c._execute("safari", json.dumps({"action": "run"}))
        assert "Got away" in out
    assert live.r.detect_context() in (GameContext.OVERWORLD, GameContext.IN_BATTLE)


def _observation(live, in_battle):
    import copy
    import main
    from agent.observation import build_observation
    s = live.r.read_state()
    run = main._RunState()
    run.current_enemy = "FOE"
    return build_observation(state=s, diff=live.r.diff(None, s), in_battle=in_battle, run=run, reader=live.r,
                             tilemap=live.rt.tilemap, ltm=copy.deepcopy(live.rt.ltm), stm=copy.deepcopy(live.rt.stm),
                             map_key=(s.map_bank, s.map_id))


def test_safari_ball_throws_consume_balls_and_a_catch_is_handled_end_to_end(live):
    """#215: safari('ball') = catch() in the Safari menu: counted by gNumSafariBalls, 'broke free' keeps the battle going, and a
    catch (with a nickname) leaves a clean overworld with the Pokémon in the party or the PC."""
    _into_the_safari_zone(live)
    caught = ""
    thrown = 0
    for _ in range(4):                                       # a few encounters: catch rates are low, so allow some luck
        if not (_safari_encounter(live) and live.c._in_safari_battle()):
            continue
        live.m.tick(120)
        for _ in range(6):
            if not live.c._in_safari_battle():
                break
            before = live.m.read8(Addr.SAFARI_BALLS)
            out = live.c._execute("safari", json.dumps({"action": "ball", "nickname": "Safari Sam"}))
            if out.startswith("No ball thrown"):                 # nickname critique (no ball spent): ask again, as the model would
                out = live.c._execute("safari", json.dumps({"action": "ball", "nickname": "Dusty Rhinoplasty"}))
            thrown += before - live.m.read8(Addr.SAFARI_BALLS)
            if out.startswith("Gotcha"):
                caught = out
                break
        if caught:
            break
        if live.c._in_safari_battle():
            live.c._execute("safari", json.dumps({"action": "run"}))
    assert thrown >= 1
    assert live.r.detect_context() in (GameContext.OVERWORLD, GameContext.IN_BATTLE), live.r.detect_context()
    if caught:
        assert live.r.detect_context() == GameContext.OVERWORLD
        assert len(live.r.read_party()) == 2 or live.r.read_boxes(), "the catch went nowhere"


def _safari_quest(live, name, rounds=40):
    """Run quest(name); a Safari battle ends the call — run from it (the model would throw balls) and resume."""
    out = ""
    for _ in range(rounds):
        out = live.c._execute("quest", json.dumps({"name": name}))
        if live.c._in_safari_battle():
            live.c._execute("safari", json.dumps({"action": "run"}))
            continue
        if "again to continue" not in out:
            break
    return out


def test_quest_strength_goes_through_the_safari_zone_to_the_warden(live):
    """#215: pays ¥500, picks up the Gold Teeth (and the Secret House's HM03 on the same visit), walks out and takes the teeth to
    the Warden for HM04, then teaches it."""
    _fly_to_fuchsia(live)
    live.set_money(5000)
    had03 = live.r.read_flag(0x239)
    out = _safari_quest(live, "strength")
    assert out.startswith("Got HM04"), out
    assert live.r.read_flag(0x23A) and live.r.read_flag(0x189) and (had03 or live.r.read_flag(0x239))
    assert live.r.read_money() == 4500 and not live.c._in_safari_zone()
    assert any(70 in (p.move_ids or []) for p in live.r.read_party())
    assert live.r.detect_context() == GameContext.OVERWORLD
    assert "already done" in live.c._execute("quest", json.dumps({"name": "strength"}))


def test_quest_surf_takes_the_secret_house_hm_and_the_gold_teeth_on_one_visit(live):
    """#215: one paid visit gets HM03 from the Secret House AND the Gold Teeth (so quest('strength') only has to see the Warden)."""
    _fly_to_fuchsia(live)
    live.set_money(5000)
    out = _safari_quest(live, "surf")
    assert live.r.read_flag(0x239) and live.r.read_flag(0x189), out           # HM03 and the Gold Teeth taken
    assert "quest('strength')" in out and live.r.read_money() == 4500 and not live.c._in_safari_zone(), out
    assert live.r.detect_context() == GameContext.OVERWORLD


def test_game_corner_prizes_coins_and_the_coin_case(live):
    """#215: the Prize Corner (coins → TM/item/Pokémon), the coin clerk (yen → coins) and the Coin Case man, on the real ROM."""
    _fly_to_celadon(live)
    live.set_flag(0x243, False)
    assert "No Coin Case" in live.c._execute("game_corner", json.dumps({"action": "status"}))
    out = ""
    for _ in range(6):
        out = live.c._execute("quest", json.dumps({"name": "coin_case"}))
        if out.startswith("Got the Coin Case"):
            break
    assert out.startswith("Got the Coin Case") and live.r.read_flag(0x243), out
    # buy coins with yen
    live.set_money(30000)
    live.set_coins(0)
    out = live.c._execute("game_corner", json.dumps({"action": "buy_coins", "amount": 100}))
    assert out.startswith("Bought 100 coins for ¥2000") and live.r.read_coins() == 100 and live.r.read_money() == 28000, out
    # not enough coins for a prize: explained, with the cost of buying the rest
    out = live.c._execute("shop", json.dumps({"item": "Thunderbolt"}))
    assert "costs 4000 coins" in out and "3900 more" in out, out
    # enough coins: the TM arrives and the coins drop by exactly its price
    live.set_coins(4100)
    had = dict(live.r.read_tmhm_pocket()).get(312, 0)
    out = live.c._execute("shop", json.dumps({"item": "TM24"}))
    assert out.startswith("Exchanged 4000 coins for TM24 Thunderbolt"), out
    assert dict(live.r.read_tmhm_pocket()).get(312) == had + 1 and live.r.read_coins() == 100
    assert live.r.detect_context() == GameContext.OVERWORLD
    # a Pokémon prize stops at its nickname question; NO keeps the species name and hands the field back
    live.set_coins(200)
    n0 = len(live.r.read_party())
    out = live.c._execute("shop", json.dumps({"item": "Abra"}))
    assert out.startswith("Exchanged 120 coins for Abra (L7)") and "answer_prompt('no')" in out, out
    assert live.c._execute("answer_prompt", json.dumps({"answer": "no"})).startswith("Kept the name ABRA")
    assert len(live.r.read_party()) == n0 + 1 and live.r.read_coins() == 80
    assert live.r.detect_context() == GameContext.OVERWORLD


def test_slot_machine_driver_plays_and_pays(live):
    """#215: seat at a machine, bet 3, stop reels on a bias-serving frame, wait for the payout, quit — coins add up exactly."""
    _fly_to_celadon(live)
    live.set_flag(0x243)
    live.set_coins(300)
    start = live.r.read_coins()
    out = live.c._execute("game_corner", json.dumps({"action": "slots", "amount": 12}))
    assert out.startswith("Played ") and "spins at 3 coins" in out, out
    assert live.r.detect_context() == GameContext.OVERWORLD and live.m.read32(Addr.GMAIN_CALLBACK2) != Addr.CB2_SLOT_MACHINE
    net = live.r.read_coins() - start
    assert f"{net:+d} coins" in out, out


def test_go_to_route_4_before_brock_stops_with_the_reason_instead_of_looping_at_pewter(live):
    """Regression: the model ran Viridian Forest → Pewter and then looped on the Gym Guide trying to reach Route 4 badge-less."""
    live.load("threemon")
    assert live.r.read_badges()[0] == 0
    out = live.c._execute("go_to", json.dumps({"destination": "Route 4"}))
    assert "Can't get to Route 4 yet" in out and "Brock" in out and "Gym Guide" in out, out
    assert live.c.last_trip_stop["reason"] == "gated"
    out = live.c._execute("grind", json.dumps({"level": 13}))
    assert live.r.read_current_map() not in ((3, 21), (3, 22)), out         # grind's relocation must not head for gated grass either


def test_foe_battler_read_matches_the_real_wild_mon_and_feeds_the_observation(live):
    """gBattleMons[1]: real moves / Speed / Attack / ability for the foe, and the roster + low-HP line built from them."""
    live.load("threemon")
    assert live.wild_battle()
    foe = live.r.read_foe_battler()
    assert foe["moves"] and all(foe["moves"]) and foe["speed"] > 0 and foe["attack"] > 0 and foe["sp_attack"] > 0, foe
    enemy = live.r.read_enemy_lead()
    from knowledge.matchup import Foe, roster
    party = live.r.read_party()
    line = roster(party, live.r.read_active_battle_species(),
                  foe=Foe(name=enemy.species_name, level=enemy.level, hp=enemy.current_hp, max_hp=enemy.max_hp, **foe))
    assert line.startswith(f"Party vs {enemy.species_name.title()}") and "ACTIVE" in line, line


def test_forced_switch_screen_is_named_in_the_observation_and_blind_presses_are_refused(live):
    """Watched-run finding: after a faint the forced party screen read as TRANSITIONING and the observation said 'press A' — a
    Gemma run pressed A/wait for 319 tool calls. Now the observation says FORCED SWITCH and press_button/advance_dialog
    point at switch_pokemon (which does leave the screen)."""
    import pytest
    live.load("forced_stuck")
    from game.menu import forced_party_screen
    if not forced_party_screen(live.m, live.r):
        pytest.skip("fixture is not on the forced party screen")
    txt = _observation(live, in_battle=False)
    assert "FORCED SWITCH" in txt and "switch_pokemon" in txt and "press A" not in txt, txt
    assert "Party vs" in txt or "Healthy:" in txt
    for out in (live.c._execute("press_button", json.dumps({"button": "A"})), live.c._execute("advance_dialog", "{}")):
        assert "switch_pokemon" in out and "forcing a replacement" in out, out
    party = live.r.read_party()
    fainted_sp = live.r.read_active_battle_species()          # live.load() heals the party structs; the battler is still down
    other = next(p for p in party if p.current_hp > 0 and p.species_id != fainted_sp)
    out = live.c._execute("switch_pokemon", json.dumps({"target": other.nickname or other.species_name}))
    assert not forced_party_screen(live.m, live.r), out


def test_catch_on_the_forced_switch_screen_says_to_switch_instead_of_stalling(live):
    """Watched runs: the lead fainted after a ball broke free; catch() then reported 'Not in a battle', 'Couldn't open the Bag in battle' or burned the watchdog's
    2.6 game-minutes on B presses the forced party screen ignores. It now names the way out at once."""
    import pytest
    live.load("forced_stuck")
    from game.menu import forced_party_screen
    if not forced_party_screen(live.m, live.r):
        pytest.skip("fixture is not on the forced party screen")
    frames = live.m.get_frame_count() if hasattr(live.m, "get_frame_count") else None
    out = live.c._execute("catch", "{}")
    assert "forcing a replacement" in out and "switch_pokemon" in out and "Healthy:" in out, out
    assert forced_party_screen(live.m, live.r)                 # nothing was pressed
    if frames is not None:
        assert live.m.get_frame_count() - frames < 60


def test_route8_fenced_grass_is_reached_by_cutting_a_tree_not_by_ping_ponging(live, monkeypatch):
    """Watched-run finding: Route 8's tall grass is a pocket walled off by two Cut trees. grind targeted it by distance, walk_to
    saw the trees as NPCs and 'engaged' them one after the other (the bounce), then the run left for Route 10 and came back.
    Now walk_to cuts the tree that is the only way in, and without Cut the grass counts as unreachable (the map is skipped)."""
    import pytest
    live.load("route8")
    if live.r.read_current_map() != (3, 26):
        pytest.skip("fixture is not on Route 8")
    c = live.c
    assert c._can_use_cut(), "the fixture's party must know Cut with the Cascade Badge"
    target = c._nearest_grass()
    assert target is not None and 34 <= target[0] <= 46 and 9 <= target[1] <= 18, target     # inside the fenced pocket
    for _ in range(40):                                       # a wild/trainer battle on the way interrupts a walk: play it out
        if live.r.detect_context().name == "IN_BATTLE":
            c._execute("flee_battle", "{}")
            if live.r.detect_context().name == "IN_BATTLE":
                c._execute("use_move", json.dumps({"move": live.r.read_active_battle_moves()[1][0]}))
            continue
        out = c._walk_to(*target)
        if live.r.read_player_pos() == target:
            break
    assert live.r.read_player_pos() == target, out
    assert c.tilemap.is_tall_grass(*target)
    assert (47, 12) not in c._cut_tree_tiles(*c.tilemap.passable_grid()[1:]), "the east Cut tree should have been cut"
    # without Cut the pocket is a dead end: grind's grass step notices, remembers the map as sealed and relocates
    live.load("route8")
    monkeypatch.setattr(c, "_can_use_cut", lambda: False)
    st = {"stuck": 0, "reloc": 0}
    for _ in range(40):
        if live.r.detect_context().name == "IN_BATTLE":
            c._execute("flee_battle", "{}")
            if live.r.detect_context().name == "IN_BATTLE":
                c._execute("use_move", json.dumps({"move": live.r.read_active_battle_moves()[1][0]}))
            continue
        monkeypatch.setattr(c, "_relocate_to_grass", lambda **kw: False)   # (only the detection is under test, not the trip)
        c._grass_step(st, "grind()")
        if (3, 26) in c._sealed_grass:
            break
    assert (3, 26) in c._sealed_grass and st["stuck"] >= 24


def test_shop_restocks_at_the_celadon_dept_store_with_substitutes(live):
    """Watched run: from Celadon, shop() routed to Saffron's Mart ('gate guards want Tea') and sat at 0 Poké Balls with ¥3044 —
    the Dept. Store was not a mart waypoint, its clerk is not at a Mart's (2,3), and it sells no Poké Ball / Potion."""
    import pytest
    live.load("celadon_gym_door")
    if live.r.read_current_map() != (10, 16):
        pytest.skip("fixture is not at the Celadon gym door")
    c = live.c
    live.set_money(6000)
    balls, supers = live.r.count_item(3), live.r.count_item(22)
    out = ""
    for _ in range(6):                                          # a wild/trainer fight on the way interrupts the trip
        out = c._execute("shop", "{}")
        if out.startswith("Bought"):
            break
        if live.r.detect_context().name == "IN_BATTLE":
            c._execute("flee_battle", "{}")
    assert out.startswith("Bought") and "Great Ball" in out and "Super Potion" in out, out         # the plan reads what this clerk lists: Great Balls / Super Potions straight away
    assert live.r.read_current_map() == (10, 1)                 # Celadon Dept. Store 2F
    assert live.r.count_item(3) > balls and live.r.count_item(22) > supers
    assert live.r.read_money() < 6000


def test_use_item_heals_the_active_battler_after_a_switch_and_reports_it(live):
    """Watched runs: after a switch / forced replacement the active Pokémon is not party slot 1. use_item judged success by the
    LEAD's HP, so a heal that landed was reported as 'Couldn't use the Super Potion — you're back in the battle' (twice in a row,
    each costing a turn). It now reads the active battler (gBattleMons[0]), and says so when the target is already at full HP."""
    live.load("threemon")
    live.give_item(13, 5)
    live.give_item(22, 3)
    assert live.wild_battle()
    c = live.c
    out = c._execute("switch_pokemon", json.dumps({"target": "Pikachu"}))
    assert "Switched in Pikachu" in out, out
    pika = next(p for p in live.r.read_party() if p.species_name.upper() == "PIKACHU")
    live.m.write16(0x02023BE4 + 0x28, 2)                     # gBattleMons[0].hp: the active Pikachu is nearly dead
    out = c._execute("use_item", json.dumps({"item": "Super Potion"}))
    assert out.startswith("Used Super Potion — Pikachu healed +") and f"/{pika.max_hp})" in out, out
    assert live.r.read_active_battle_hp() == pika.max_hp
    again = c._execute("use_item", json.dumps({"item": "Potion"}))
    assert "already at full HP" in again, again


def test_a_revive_in_battle_goes_to_the_fainted_bench_member(live):
    """Watched run (Lorelei): use_item('Revive', target='Raichu') in battle -> "Couldn't use the Revive — you're back in the battle" twice (13 s each). The battle
    version ignored `target`: the party screen's cursor starts on the ACTIVE battler, who is alive, so every A answered "it won't have any effect"."""
    live.load("threemon")
    live.give_item(24, 3)
    def revives_held():
        return sum(q for i, q in live.r.read_items_pocket() if i == 24)          # the fixture's own stack and the given one are separate slots

    revives = revives_held()
    party = live.r.read_party()
    assert len(party) >= 3
    victim = party[2]
    live.m.unrestricted_writes = True
    live.m.write16(Addr.PARTY_DATA + 100 * 2 + 0x56, 0)         # the third member is down
    assert live.wild_battle()
    c = live.c
    out = c._execute("use_item", json.dumps({"item": "Revive", "target": victim.species_name}))
    assert out.startswith("Used Revive —") and "back on its feet" in out, out
    assert next(p for p in live.r.read_party() if p.species_id == victim.species_id).current_hp > 0
    assert revives_held() == revives - 1
    again = c._execute("use_item", json.dumps({"item": "Revive"}))        # nobody is down any more
    assert "Nobody has fainted" in again, again
    assert live.r.detect_context().name == "IN_BATTLE"


def test_shop_with_too_little_money_says_so_and_stops_the_readiness_nag(live):
    """Watched run: 13 heal→shop trips at ¥600 'bought nothing' because the Dept. Store's cheapest ball / potion cost more, while the
    READINESS block kept saying shop()."""
    import pytest
    live.load("celadon_gym_door")
    if live.r.read_current_map() != (10, 16):
        pytest.skip("fixture is not at the Celadon gym door")
    c = live.c
    live.set_money(300)
    out = ""
    for _ in range(6):
        out = c._execute("shop", "{}")
        if "bought nothing" in out:
            break
        if live.r.detect_context().name == "IN_BATTLE":
            c._execute("flee_battle", "{}")
    assert "you have ¥300" in out and "Earn more first" in out, out
    assert c.ltm.data.get("shop_broke_at") == 300
    c.ltm.data.pop("shop_broke_at", None)


def test_rocket_hideout_quest_ends_with_the_silph_scope_and_back_in_celadon(live):
    """quest('rocket_hideout') end to end on the real ROM (~5 min): Game Corner Grunt + poster → B1F → B2F → the B3F spinner maze (arrow
    tiles slide the player across plain floor to a stop tile — planned by find_path_spin) → B4F west Grunt + Lift Key → the elevator
    (B2F door; the panel list driven by hand; door (2,5)) → B4F south corridor → the two door Grunts open the barrier → Giovanni →
    Silph Scope → the elevator to B1F → the south-wing Grunt opens the barrier → out to Celadon City."""
    import pytest
    live.load("celadon_gym_door")
    if live.r.read_current_map() != (10, 16):
        pytest.skip("fixture is not at the Celadon gym door")
    c = live.c
    out = ""
    for _ in range(12):
        live.heal_hp()
        if live.r.detect_context().name == "IN_BATTLE":
            c._auto_fight()
            continue
        out = c._execute("quest", json.dumps({"name": "rocket_hideout", "auto_trainers": True}))
        if 359 in live.r.read_key_items() and "Got the Silph Scope" in out:
            break
    assert 359 in live.r.read_key_items(), out                       # ITEM_SILPH_SCOPE
    assert 356 in live.r.read_key_items()                            # the Lift Key on the way
    assert "Got the Silph Scope" in out and live.r.read_current_map() == (3, 6), out
    assert "already done" in c._execute("quest", json.dumps({"name": "rocket_hideout"}))


def test_tea_quest_then_the_saffron_gate_guard_lets_you_in(live):
    """quest('tea'): the old woman in Celadon Mansion 1F gives the Tea; go_to Saffron City walks into the Route 7 gate house, the guard drinks
    it (the key item is consumed, FLAG_GOT_TEA stays) and — with only ONE of the doormat's two warp tiles firing — _probe_warp finds the
    one that does. The Saffron gate then counts as met by the flag, not by the (gone) item."""
    import pytest
    live.load("celadon_gym_door")
    if live.r.read_current_map() != (10, 16):
        pytest.skip("fixture is not at the Celadon gym door")
    c = live.c
    live.set_badges(0b1111)                       # the fixture predates Erika: with the Rainbow Badge the Hideout and the Tea are open
    listing = c._execute("quest", "{}")
    assert "▶ tea" in listing and "▶ rocket_hideout" in listing and "… pokemon_tower" in listing, listing
    assert "No script for this one yet" not in c._execute("quest", json.dumps({"name": "silph_co"}))      # silph_co has a driver now: it answers (here: the readiness warning), never "no script"
    tower = c._execute("quest", json.dumps({"name": "pokemon_tower"}))
    if "Silph Scope" not in tower:                                                                          # the first call may be the readiness warning (a 2nd call proceeds)
        tower = c._execute("quest", json.dumps({"name": "pokemon_tower"}))
    assert "Silph Scope" in tower                                                                           # the Tower's script says what it needs
    out = ""
    for _ in range(6):
        live.heal_hp()
        if live.r.detect_context().name == "IN_BATTLE":
            c._auto_fight()
            continue
        out = c._execute("quest", json.dumps({"name": "tea"}))
        if live.r.read_flag(0x2A6):
            break
    assert live.r.read_flag(0x2A6) and 369 in live.r.read_key_items() and out.startswith("Got the Tea"), out
    assert "already done" in c._execute("quest", json.dumps({"name": "tea"})).lower() or "already have" in c._execute("quest", json.dumps({"name": "tea"}))
    for _ in range(8):
        live.heal_hp()
        if live.r.detect_context().name == "IN_BATTLE":
            c._auto_fight()
            continue
        c._execute("go_to", json.dumps({"destination": "Saffron City", "force": True}))
        if tuple(live.r.read_current_map()) == (3, 10):
            break
    assert tuple(live.r.read_current_map()) == (3, 10), "never got into Saffron City"
    assert 369 not in live.r.read_key_items() and live.r.read_flag(0x2A6)           # the guard drank it; the flag stays


def test_lavender_story_tower_flute_snorlax_end_to_end(live):
    """quest('pokemon_tower') → quest('poke_flute') → quest('snorlax') on the real ROM, staged by flying to Lavender with the Silph Scope: the
    tower's 7 floors (ghost wilds, the rival's trigger on 2F, the 6F Marowak ghost, the three Grunts on 7F), Fuji's warp to his house, the flute,
    then Route 12: the gate house that cuts the north half off, the long walk south and the Snorlax prompt (YES) and fight."""
    import pytest
    live.load("celadon_gym_door")
    if live.r.read_current_map() != (10, 16):
        pytest.skip("fixture is not at the Celadon gym door")
    c = live.c
    c._execute("go_to", json.dumps({"destination": "Celadon City"}))                  # the fixture is indoors; Fly needs the open air
    live.fly_to("lavender town", key_items=(359,))                                      # Silph Scope in the bag

    def run(name, done, rounds=30):
        out = ""
        for _ in range(rounds):
            live.heal_hp()
            if live.r.detect_context().name == "IN_BATTLE":
                if c._hand_back_reason():                                                    # the rival's Pidgeotto and its Sand Attacks: the turn is the model's, so do what the message says
                    from game.memory_reader import active_slot
                    party = live.r.read_party()
                    out_i = active_slot(live.r, party)
                    best = max((i for i, p in enumerate(party) if i != out_i and p.current_hp > 0), key=lambda i: party[i].level)
                    c._execute("switch_pokemon", json.dumps({"target": str(best + 1)}))
                else:
                    c._auto_fight()
                continue
            out = c._execute("quest", json.dumps({"name": name, "auto_trainers": True}))
            if done():
                break
        return out
    out = run("pokemon_tower", lambda: live.r.read_flag(0x23C))
    assert live.r.read_flag(0x23C), out                                                 # FLAG_RESCUED_MR_FUJI
    out = run("poke_flute", lambda: live.r.read_flag(0x23D), rounds=6)
    assert live.r.read_flag(0x23D) and 350 in live.r.read_key_items(), out              # the Poké Flute
    out = run("snorlax", lambda: live.r.read_flag(0x253))
    assert live.r.read_flag(0x253), out                                                  # FLAG_WOKE_UP_ROUTE_12_SNORLAX
    assert "already awake" in c._execute("quest", json.dumps({"name": "snorlax"})) or "already done" in c._execute("quest", json.dumps({"name": "snorlax"}))


def test_pokemon_mansion_quest_gets_the_secret_key(live):
    """quest('pokemon_mansion') on the real ROM, staged by flying to Cinnabar: the global statue switch (pressed from the tile SOUTH of a statue,
    facing up), the directional stairs (stand on the tile, hold their button), the 3F hole down to 1F, the stairs to B1F and two more presses —
    all planned by knowledge.mansion_route from decomp data (tools/gen_mansion.py) — then the Secret Key at B1F (5,7)."""
    import pytest
    live.load("celadon_gym_door")
    if live.r.read_current_map() != (10, 16):
        pytest.skip("fixture is not at the Celadon gym door")
    c = live.c
    live.strong_lead()                                       # this is about the route: a lost battle sends the player back to Celadon, which the staged flight left no road from
    c._execute("go_to", json.dumps({"destination": "Celadon City"}))
    live.fly_to("cinnabar island")
    out = ""
    for _ in range(40):
        live.heal_hp()
        if live.r.detect_context().name == "IN_BATTLE":
            live.fight_on()
            continue
        out = c._execute("quest", json.dumps({"name": "pokemon_mansion", "auto_trainers": True}))
        if 351 in live.r.read_key_items():
            break
    assert 351 in live.r.read_key_items(), out                                  # ITEM_SECRET_KEY
    assert out.startswith("Got the Secret Key")


def _staged_gym(live, town, beaten, approach, gym_map, flags=(), key_items=()):
    """Fly to `town`, mark every trainer beaten (so the test is about NAVIGATION: a fight on the way is noise), go_to the gym and call challenge_leader()
    until the player stands on the Leader's approach tile. Returns the last message."""
    live.load("celadon_gym_door")
    live.c._execute("go_to", json.dumps({"destination": "Celadon City"}))
    live.fly_to(town, flags=flags, key_items=key_items)
    c = live.c
    old = list(c.ltm.data.get("gyms_beaten", []))
    c.ltm.data["gyms_beaten"] = beaten
    try:
        live.defeat_all_trainers()
        c._execute("go_to", json.dumps({"destination": "Gym", "force": True}))
        assert tuple(live.r.read_current_map()) == gym_map, "never got into the gym"
        out = ""
        for _ in range(6):
            out = c._execute("challenge_leader", "{}")
            if tuple(live.r.read_player_pos()) == approach:
                break
        assert tuple(live.r.read_player_pos()) == approach, out
        return out
    finally:
        c.ltm.data["gyms_beaten"] = old


def test_giovanni_gym_spinner_maze_reaches_the_leader(live):
    """Viridian Gym: arrow tiles slide the player (find_path_spin in walk_to)."""
    _staged_gym(live, "viridian city", ["Brock", "Misty", "Lt. Surge", "Erika", "Koga", "Sabrina", "Blaine"], (2, 3), (5, 1))


def test_koga_gym_invisible_walls_reach_the_leader(live):
    """Fuchsia Gym: the invisible walls are real collisions, so the live grid already has them."""
    _staged_gym(live, "fuchsia city", ["Brock", "Misty", "Lt. Surge", "Erika"], (7, 14), (11, 3))


def test_sabrina_gym_teleport_pads_reach_the_leader(live):
    """Saffron Gym: 30 pads, each teleporting to a partner pad (knowledge.gym_pads plans the chain; walk_to must not cross a pad by accident).
    The Rockets are gone (FLAG_HIDE_SAFFRON_ROCKETS) so the city's gym door is open."""
    _staged_gym(live, "saffron city", ["Brock", "Misty", "Lt. Surge", "Erika", "Koga"], (14, 12), (14, 3), flags=(0x3E,))


def test_blaine_gym_quiz_doors_reach_the_leader(live):
    """Cinnabar Gym: six quiz machines (YES / NO per the decomp, pressed from the tile south of the machine). The gym door unlocks at map load when
    the Secret Key's hide flag (0x1A8) is set."""
    _staged_gym(live, "cinnabar island", ["Brock", "Misty", "Lt. Surge", "Erika", "Koga", "Sabrina"], (5, 5), (12, 0), flags=(0x1A8,), key_items=(351,))


def test_silph_co_quest_clears_the_building(live, monkeypatch):
    """quest('silph_co') on the real ROM, staged by flying to Saffron: the floors are solved by knowledge.silph_route (stairs, teleport pads, card-key
    doors), the Card Key comes from the 5F item ball, the worker on 7F gives the Lapras, Giovanni's scene starts on 11F and the President hands over
    the Master Ball."""
    import pytest
    import config
    for k in ("STARTER", "PLAYER_NAME", "RIVAL_NAME"):             # nothing in .env chose for the model: the Lapras's nickname is its call
        monkeypatch.setattr(config, k, "")
    live.load("celadon_gym_door")
    if live.r.read_current_map() != (10, 16):
        pytest.skip("fixture is not at the Celadon gym door")
    c = live.c
    c._execute("go_to", json.dumps({"destination": "Celadon City"}))
    live.fly_to("saffron city", flags=(0x23C, 0x2A6))                  # Fuji rescued: the Rocket guard at the Silph door falls asleep
    live.league_ready(42)                                        # past the bosses' bar (L40 best, four at L32+): a shorter team trains on the floors first (test_silph_co_trains_on_the_floors_first)
    live.strong_lead()                                           # a L60 lead (like the Victory Road test): the fixture's L36 lost the 7F rival fight whenever the frame timing shifted its dice
    out, named = "", ""
    for _ in range(80):
        live.boost_party()                                       # the fixture party is far under the Rockets / rival / Giovanni
        live.patch_mon(0, moves=[75, 22, 33, 0], pps=[25, 25, 35, 0])
        if live.r.detect_context().name == "IN_BATTLE":
            c._auto_fight()
            continue
        out = c._execute("quest", json.dumps({"name": "silph_co", "auto_trainers": True}))
        if "gave you a LAPRAS" in out:                           # the worker's gift: the nickname is the MODEL's call (answer_prompt, then enter_name)
            assert "enter_name(" in out, out
            if "answer_prompt('yes')" in out:
                c._execute("answer_prompt", json.dumps({"answer": "yes"}))
            named = c._execute("enter_name", json.dumps({"name": "Nessie"}))
            assert named.startswith("Named"), named
            continue
        if live.r.read_flag(0x250) and live.r.read_flag(0x246):
            break
    assert 355 in live.r.read_key_items(), out                                  # the Card Key
    assert named.startswith("Named") and "Nessie" in named, named              # (the fixture's party is full, so the Lapras went to the PC box — named all the same)
    assert live.r.read_flag(0x246), out                                         # FLAG_GOT_LAPRAS_FROM_SILPH
    assert live.r.read_flag(0x250), out                                         # FLAG_GOT_MASTER_BALL_FROM_SILPH


def test_silph_co_trains_on_the_floors_first(live):
    """A team short of the bosses' bar (the fixture's L36 ace) is trained on Silph Co.'s floor trainers: quest('silph_co') beats Rockets floor by floor and
    never steps on the rival's (7F) or Giovanni's (11F) trigger tiles — the Lapras and Giovanni flags stay clear."""
    import pytest
    from knowledge.area_sweeps import AREAS
    live.load("celadon_gym_door")
    if live.r.read_current_map() != (10, 16):
        pytest.skip("fixture is not at the Celadon gym door")
    c = live.c
    c._execute("go_to", json.dumps({"destination": "Celadon City"}))
    live.fly_to("saffron city", flags=(0x23C, 0x2A6))
    c._ready_warned.add("silph_co")                                  # the supplies warning is not what this test is about
    flags = [f for f, *_ in AREAS["Silph Co."]["trainer_pos"]]
    out = ""
    for _ in range(40):
        live.boost_party(hp=None)                                    # survive the Rockets; the LEVELS stay short of the bar, so it keeps training
        if live.r.detect_context().name == "IN_BATTLE":
            if c._hand_back_reason():                                    # Smokescreen: the autopilot leaves the fight to the model, so switch as the model would
                party = live.r.read_party()
                out_now = live.r.read_active_battle_species()
                c._execute("switch_pokemon", json.dumps({"target": str(next(i for i, p in enumerate(party, 1) if p.current_hp and p.species_id != out_now))}))
            c._auto_fight()
            continue
        out = c._execute("quest", json.dumps({"name": "silph_co", "auto_trainers": True}))
        assert out.startswith("TRAINING in Silph Co."), out
        if "worn down" in out:
            c._execute("heal", "{}")
        if sum(live.r.read_flag(f) for f in flags) >= 6:
            break
    assert sum(live.r.read_flag(f) for f in flags) >= 6, out
    assert not live.r.read_flag(0x246) and not live.r.read_flag(0x3E), out      # neither the rival's scene (it precedes the Lapras) nor Giovanni's


def test_victory_road_quest_reaches_indigo_plateau(live):
    """quest('victory_road') on the real ROM, staged by flying to Viridian with all eight badges, Surf + Strength on the lead and a level-60 lead
    (the fixture party is 10-30 levels under the cave's wild Pokémon): go_to carries it through Route 22's rival, Route 23's badge guards and the
    river; inside, knowledge.vr_route plans the three floors — 1F's switch boulder (19 pushes), 2F's west switch, the boulder dropped down 3F's hole
    to 2F's second switch, the 3F side room (a double battle) and 2F's east exit — and go_to walks Route 23's north half to Indigo Plateau."""
    import pytest
    live.load("celadon_gym_door")
    if live.r.read_current_map() != (10, 16):
        pytest.skip("fixture is not at the Celadon gym door")
    c = live.c
    c._execute("go_to", json.dumps({"destination": "Celadon City"}))
    live.fly_to("viridian city", badges=0xFF)
    live.strong_lead()
    out = ""
    for _ in range(60):
        if live.r.detect_context().name != "IN_BATTLE":
            live.boost_party()                                                       # between battles only: a level-up recomputes the stats
            live.patch_mon(0, moves=[75, 57, 70, 19], pps=[25, 15, 15, 15])          # Razor Leaf, Surf, Strength, Fly (the cave is gated on Fly)
        else:
            c._auto_fight()
            continue
        out = c._execute("quest", json.dumps({"name": "victory_road", "auto_trainers": True}))
        if live.r.read_flag(0x899):
            break
    assert live.r.read_flag(0x899), out                                          # FLAG_VISITED_INDIGO_PLATEAU


def test_under_levelled_party_is_kept_away_from_cerulean_rival(live):
    """A watched run: grind() relocated to Route 24 and the autopilot lost to the rival's ambush at Cerulean's north exit over and over, reporting
    'no tall grass is reachable'. With the party's best at L19 and the scene undone, Route 24 is gated: go_to says so (rival, L21) and grind() never
    walks north; with the best at L21 the gate opens."""
    import pytest
    live.load("celadon_gym_door")
    if live.r.read_current_map() != (10, 16):
        pytest.skip("fixture is not at the Celadon gym door")
    c = live.c
    c._execute("go_to", json.dumps({"destination": "Celadon City"}))
    live.fly_to("cerulean city")                                                     # Fly needs the badges; the run in question had two
    live.set_badges(0b11)
    live.set_flag(0x29B, False)                                                      # the rival scene (FLAG_GOT_FAME_CHECKER) has not happened
    for slot, lv in enumerate((19, 16, 16, 15, 14, 13)):
        live.patch_mon(slot, level=lv)
    out = c._execute("go_to", json.dumps({"destination": "Route 24", "force": True}))
    assert "rival" in out and "L21" in out, out
    assert tuple(live.r.read_current_map())[0] == 3                                  # still outdoors in Cerulean's region, not walked north
    live.patch_mon(0, level=21)
    out = c._execute("go_to", json.dumps({"destination": "Route 24", "force": True}))
    assert "rival" not in out or "ambush" not in out


def test_grind_from_route_4_pocket_goes_back_to_route_3_not_round_to_route_22(live):
    """Regression (watched run): the Mt. Moon-side Pokémon Center exits into Route 4's west pocket, where no grass is reachable; NO_WALK
    wrongly blocked Route 3 one step south, so grind walked the party to Route 22 (wild L2-5) and the misleading SS-ticket gate hint was shown."""
    live.load("route3_weak_team")
    live.c._execute("go_to", json.dumps({"destination": "Pokemon Center"}))
    live.c._execute("walk_to", json.dumps({"x": 7, "y": 8}))
    assert tuple(live.r.read_current_map()) == (3, 22)
    out = live.c._execute("grind", json.dumps({"level": 20}))
    assert tuple(live.r.read_current_map()) == (3, 21), out


def test_shift_style_offers_the_free_switch_with_a_lagging_teammate_after_a_trainer_mon_faints(live):
    """Battle Style SHIFT on the real ROM: Surge's Voltorb faints with Ivysaur (L30) out and five L22 teammates behind it. The 'Will you change
    POKéMON?' box comes up, the result puts it to the model with the lagging teammate to send in, and nothing is switched until the model says so."""
    from game.options import apply_battle_style
    live.load("vermilion_gym_surge")
    apply_battle_style(live.m, "shift")
    c = live.c
    ace = live.r.read_party()[0].species_id
    offer = ""
    for _ in range(40):
        live.heal_hp()
        if live.r.detect_context().name != "IN_BATTLE":
            c._execute("challenge_leader", json.dumps({}))
            continue
        moves = live.r.read_active_battle_moves()[1]
        out = c._execute("use_move", json.dumps({"move": moves[0]}))
        if "FREE SWITCH" in out:
            offer = out
            break
    assert offer, "the free switch was never offered"
    assert c._shift_prompt_live() and live.r.read_active_battle_species() == ace, offer
    name = re.search(r"switch_pokemon\('([^<']+)'\) to send it in", offer).group(1)
    out = c._execute("switch_pokemon", json.dumps({"target": name}))
    assert "FREE switch" in out and not c._shift_prompt_live(), out
    assert live.r.read_active_battle_species() != ace


def test_free_switch_offer_names_the_trainers_next_pokemon(live, monkeypatch):
    """Watched-run request: the 'Surge is about to use <it>! Will you change POKéMON?' box names the NEXT foe, but the model only got 'its next Pokémon'.
    The game has already chosen it (gBattleTextBuff2 holds its gEnemyParty index), so the offer must name that exact Pokémon with its types."""
    from game.options import apply_battle_style
    live.load("vermilion_gym_surge")
    apply_battle_style(live.m, "shift")
    c = live.c
    out = ""
    for _ in range(40):
        live.heal_hp()
        if live.r.detect_context().name != "IN_BATTLE":
            c._execute("challenge_leader", json.dumps({}))
            continue
        out = c._execute("use_move", json.dumps({"move": live.r.read_active_battle_moves()[1][0]}))
        if c._shift_prompt_live():
            break
    assert c._shift_prompt_live(), out
    nxt = live.r.read_next_foe()
    assert nxt is not None and nxt.current_hp > 0
    assert "NEXT FOE" in out and nxt.species_name.title() in out, out
    c._decline_shift_prompt()


def test_grind_walks_through_route_9s_cut_tree_to_the_grass(live):
    """Regression (watched run): Route 9's grass is behind a Cut tree AND a ledge hop. The Cut planner ignored ledges, so walk_to said 'no path' at the
    map's west edge and grind() relocated Route 11 <-> Route 9 six times. The tree must be cut and the grass reached."""
    live.load("vermilion_gym_surge")
    c = live.c
    for _ in range(8):
        c._execute("go_to", json.dumps({"destination": "Route 9", "force": True}))
        if live.r.detect_context().name == "IN_BATTLE":
            c._auto_fight()
        elif tuple(live.r.read_current_map()) == (3, 27):
            break
    assert tuple(live.r.read_current_map()) == (3, 27)
    for _ in range(8):                                   # trainers on the route interrupt the walk
        c._walk_to(7, 5)
        if live.r.detect_context().name == "IN_BATTLE":
            c._auto_fight()
        elif tuple(live.r.read_player_pos()) == (7, 5):
            break
    assert tuple(live.r.read_player_pos()) == (7, 5)


def test_shop_sell_turns_treasure_into_money_and_keeps_the_potions(live):
    """shop(sell=true) at a Mart on the real ROM (#270): the clerk's SELL → the bag → A, A, A per unit. Treasure goes, money rises by its price,
    Potions are untouched, a named protected item is refused, and a second call with nothing left says so."""
    live.load("vermilion_gym_surge")
    c = live.c
    for _ in range(8):                                    # the gym trainer is on the way out
        c._execute("go_to", json.dumps({"destination": "Mart", "force": True}))
        if live.r.detect_context().name == "IN_BATTLE":
            c._auto_fight()
        elif tuple(live.r.read_current_map()) == (9, 5):
            break
    live.heal_hp()
    live.give_item(110, 2)
    live.give_item(106, 3)
    held = {i: live.r.count_item(i) for i in (14, 17, 15, 18)}              # cures: must survive (a spare A once sold the neighbours of a sold stack)
    money = live.r.read_money()
    out = c._execute("shop", json.dumps({"sell": True, "item": "pearl", "quantity": 3}))
    assert out.startswith("Sold 3× Pearl"), out
    out = c._execute("shop", json.dumps({"sell": True}))                     # whatever treasure is left: the fixture holds a Nugget of its own
    assert out.startswith("Sold") and "Nugget" in out, out
    assert live.r.count_item(106) == 0 and not any(i in live.r.read_bag() for i in (110, 106))
    assert live.r.read_money() > money + 2 * 5000 + 3 * 700 - 1
    assert {i: live.r.count_item(i) for i in held} == held
    assert "Not selling" in c._execute("shop", json.dumps({"sell": True, "item": "antidote"}))
    assert "Nothing spare" in c._execute("shop", json.dumps({"sell": True}))


def test_forget_move_deletes_an_hm_move_at_the_fuchsia_move_deleter(live):
    """forget_move on the real ROM (#273): the Move Deleter removes an HM move that the normal forget prompt refuses. Staged by flying to Fuchsia with a
    Pokémon that knows Cut / Surf / Strength / Tackle; the last Cut in the party is protected, and an unknown move is reported."""
    import pytest
    live.load("celadon_gym_door")
    if live.r.read_current_map() != (10, 16):
        pytest.skip("fixture is not at the Celadon gym door")
    c = live.c
    c._execute("go_to", json.dumps({"destination": "Celadon City"}))
    live.fly_to("fuchsia city")
    live.patch_mon(1, moves=[15, 57, 70, 33], pps=[30, 15, 15, 35])
    assert "only one who knows Cut" in c._execute("forget_move", json.dumps({"pokemon": "2", "move": "Cut"}))
    assert "doesn't know" in c._execute("forget_move", json.dumps({"pokemon": "2", "move": "Fly"}))
    out = c._execute("forget_move", json.dumps({"pokemon": "2", "move": "Tackle"}))
    assert "forgot Tackle" in out, out
    assert "Tackle" not in live.r.read_party()[1].move_names
    out = c._execute("forget_move", json.dumps({"pokemon": "2", "move": "Cut", "force": True}))        # an HM move: only the Deleter can
    assert "forgot Cut" in out, out
    assert [m for m in live.r.read_party()[1].move_names if m] == ["Surf", "Strength"], live.r.read_party()[1].move_names     # nothing else went with it
    assert tuple(live.r.read_current_map()) == (11, 9) and live.r.detect_context().name == "OVERWORLD"


def test_elite_four_quest_clears_the_league_to_the_hall_of_fame(live):
    """quest('elite_four') on the real ROM (#259), staged by flying to Indigo Plateau with all eight badges and a boosted L70 lead: prep at the Center
    (heal, shop, save to slot 3), the north door, the five sealed rooms (the forced walk up each, the leader's talk, the door opening on the win) and the
    Hall of Fame, which sets FLAG_SYS_GAME_CLEAR. The credits, soft reset, Continue and recap are played out before the call returns. Every foe is made one hit from fainting so the test is about the driver, not the damage race."""
    import pytest
    from game.constants import Addr
    live.load("celadon_gym_door")
    if live.r.read_current_map() != (10, 16):
        pytest.skip("fixture is not at the Celadon gym door")
    c = live.c
    c._execute("go_to", json.dumps({"destination": "Celadon City"}))
    live.fly_to("indigo plateau", badges=0xFF)
    live.strong_lead(level=70, exp=344960)
    live.league_ready(58)
    live.patch_mon(0, level=70, exp=344960)
    foe = Addr.BATTLE_MON0_SPECIES + 0x58
    use_move = c._use_move

    def weak_foe(name):
        if live.m.read16(foe) and live.m.read16(foe + 0x28) > 1:
            live.m.write16(foe + 0x28, 1)
        return use_move(name)
    c._use_move = weak_foe
    out = ""
    try:
        for _ in range(60):
            if live.r.detect_context().name == "IN_BATTLE":
                c._auto_fight()
                continue
            live.boost_party()
            live.patch_mon(0, moves=[63, 89, 58, 57], pps=[5, 10, 10, 15])
            out = c._execute("quest", json.dumps({"name": "elite_four", "auto_trainers": True}))
            if live.r.read_flag(0x82C):
                break
    finally:
        del c._use_move                                                                  # the shared client must not keep the one-hit foes for the next test
    assert live.r.read_flag(0x82C), out                                                  # FLAG_SYS_GAME_CLEAR
    assert "HALL OF FAME: you WON" in out, out
    assert tuple(live.r.read_current_map()) == (3, 0) and live.r.detect_context().name == "OVERWORLD", live.r.read_current_map()     # Pallet Town, in control
    assert "hall_of_fame" in c.ltm.data["milestones"] and c.ltm.data["league_losses"] == 0                                          # a win, and not booked as a loss


def test_league_prep_sells_treasure_at_the_plateau_clerk_and_buys_revives_and_max_potions(live):
    """The Plateau's Pokémon Center has a clerk (Full Restores, Max Potions, Revives): with ¥1500 and four Nuggets the League prep sells the treasure there
    (the sell bag opens on the LAST used pocket — here the empty Poké Balls pocket — so the driver must switch to Items) and spends the money on Revives, then
    Max Potions (the cheaper full heal); team_report shows the MONEY line while the money is short."""
    live.load("league_door")
    c = live.c
    live.set_money(1500)
    live.give_item(110, 3)
    assert "MONEY:" in c._execute("team_report", json.dumps({}))
    note = c._league_prep("quest('elite_four')")
    assert "Sold" in note and "Revive" in note and "Max Potion" in note, note
    bag = live.r.read_bag()
    assert 110 not in bag and bag.get(24, 0) >= 4 and bag.get(20, 0) >= 1, bag


def test_a_league_loss_resets_the_rooms_and_quest_elite_four_starts_over(live):
    """The loss path on the real ROM (#259): losing in Agatha's room heals the party, takes money, clears every FLAG_DEFEATED_* and respawns at the
    Plateau's Pokémon Center (the decomp's DoWhiteOut → EventScript_ResetEliteFourEnd) — and quest('elite_four') then goes back in from Lorelei."""
    from game.constants import Addr
    live.load("league_agatha")
    c = live.c
    live.league_ready(58)
    live.give_item(21, 12)                                       # supplies enough that the one-time supplies warning does not eat the first quest call
    live.give_item(24, 4)
    assert live.r.read_flag(0x4B8) and live.r.read_flag(0x4B9) and not live.r.read_flag(0x4BA)
    money = live.r.read_money()
    for _ in range(6):                                           # talk to Agatha without the autopilot: a battle starts
        c._execute("quest", json.dumps({"name": "elite_four", "auto_trainers": False}))
        if live.r.detect_context().name == "IN_BATTLE":
            break
    assert live.r.detect_context().name == "IN_BATTLE"
    for slot in range(len(live.r.read_party())):                 # every Pokémon at 0 HP: the next turn is the loss
        live.m.write16(Addr.PARTY_DATA + 100 * slot + 0x56, 0)
    live.m.write16(Addr.BATTLE_MON0_SPECIES + 0x28, 0)
    for _ in range(80):
        live.m.tap("A")
        live.m.tick(30)
        if tuple(live.r.read_current_map()) == (13, 0):
            break
    live.m.tick(120)
    assert tuple(live.r.read_current_map()) == (13, 0)                                   # the Plateau's Pokémon Center
    assert not any(live.r.read_flag(f) for f in (0x4B8, 0x4B9, 0x4BA, 0x4BB, 0x4BC))      # the whole League is reset
    assert live.r.read_money() < money and all(p.current_hp > 0 for p in live.r.read_party())
    for _ in range(6):
        c._execute("quest", json.dumps({"name": "elite_four", "auto_trainers": False}))
        if live.r.detect_context().name == "IN_BATTLE":
            break
    assert tuple(live.r.read_current_map()) == (1, 75)                                   # back in Lorelei's room
    assert c.ltm.data["league_losses"] == 1                                              # the loss was counted (the optional level rule raises the bar from it)


def test_the_credits_end_in_a_soft_reset_and_continue_lands_in_pallet_town(live):
    """What happens after the Champion (#259), on the native backend: the Hall of Fame sets FLAG_SYS_GAME_CLEAR, the game returns to Indigo Plateau and rolls
    the credits (~14,000 frames), then SOFT-RESETS to the title screen (RAM empty for a moment, then the attract-mode loop); the battery save holds the cleared
    game, and Continue puts you in Pallet Town with the badges and the flag, after the "Previously on your quest" recap. game.league_ending plays all of it
    inside the tool call that reached the Hall of Fame."""
    from game.constants import Addr
    live.load("league_champion")
    c = live.c
    foe = Addr.BATTLE_MON0_SPECIES + 0x58
    use_move = c._use_move

    def weak_foe(name):
        if live.m.read16(foe) and live.m.read16(foe + 0x28) > 1:
            live.m.write16(foe + 0x28, 1)
        return use_move(name)
    c._use_move = weak_foe
    live.league_ready(58)
    for _ in range(40):
        if live.r.detect_context().name == "IN_BATTLE":
            c._auto_fight()
            continue
        c._execute("quest", json.dumps({"name": "elite_four", "auto_trainers": True}))
        if live.r.read_flag(0x82C):
            break
    assert tuple(live.r.read_current_map()) == (3, 0) and live.r.detect_context().name == "OVERWORLD"     # Pallet Town, in control
    assert live.r.read_flag(0x82C) and live.r.read_badges()[0] == 8 and len(live.r.read_party()) == 6
    made = live.dir / "post_hof.ss1"        # the post-game fixture (Pallet Town, game cleared, 8 badges): the Sevii / Mewtwo / roamer work starts here
    if not made.exists():                   # made once: rewriting it on every run changed where a dozen other tests start, while other shards were reading it
        live.m.save_state_file(str(made))


def test_flash_and_fly_quests_collect_the_hms(live):
    """quest('flash') and quest('fly') on the real ROM (#268, #293): the Route 2 east building's Aide gives HM05 once 10 species are seen (the fixture has seen
    52), and the Route 16 house's woman gives HM02 — reached from Celadon by go_to through the region graph's Cut-tree link: cut the tree at (41,11), take the
    UPPER gatehouse and walk west (no Poké Flute: the Snorlax guards only the lower road)."""
    import pytest
    live.load("celadon_gym_door")
    if live.r.read_current_map() != (10, 16):
        pytest.skip("fixture is not at the Celadon gym door")
    c = live.c
    c._execute("go_to", json.dumps({"destination": "Celadon City"}))
    assert not live.r.read_flag(0x238)
    live.patch_mon(0, moves=[75, 15, 33, 22], pps=[25, 30, 35, 25])                       # Razor Leaf, Cut, Tackle, Vine Whip
    for _ in range(10):
        out = c._execute("quest", json.dumps({"name": "fly", "auto_trainers": True}))
        if live.r.read_flag(0x238):
            break
        if live.r.detect_context().name == "IN_BATTLE":
            c._auto_fight()
    assert live.r.read_flag(0x238), out                                                   # FLAG_GOT_HM02
    for _ in range(8):                                                                     # out of the house (and past Route 16's trainers): Fly works outdoors only
        c._execute("go_to", json.dumps({"destination": "Celadon City", "force": True}))
        if live.r.detect_context().name == "IN_BATTLE":
            c._auto_fight()
        elif tuple(live.r.read_current_map()) == (3, 6):
            break
    live.fly_to("viridian city", badges=0xFF)
    live.patch_mon(0, moves=[75, 15, 33, 22], pps=[25, 30, 35, 25])                       # Cut: Route 2's east building is past a tree
    for _ in range(8):
        out = c._execute("quest", json.dumps({"name": "flash", "auto_trainers": True}))
        if live.r.read_flag(0x23B):
            break
        if live.r.detect_context().name == "IN_BATTLE":
            c._auto_fight()
    assert live.r.read_flag(0x23B), out                                                   # FLAG_GOT_HM05


def test_early_gift_quests_dig_hitmon_and_magikarp(live):
    """quest('dig') / quest('hitmon') / quest('magikarp') on the real ROM (#278): the Cerulean thief gives TM28 back after a battle, the Fighting Dojo's master
    is beaten and the Pokémon the MODEL chose (here Hitmonchan) taken (a one-time choice; the party is full so it goes to the PC box, the 'nickname?' box is declined), and the Route 4 salesman
    sells a Magikarp for ¥500 (reached from Pewter: from Cerulean's side of Route 4 go_to stalls at the east end)."""
    import pytest
    live.load("celadon_gym_door")
    if live.r.read_current_map() != (10, 16):
        pytest.skip("fixture is not at the Celadon gym door")
    c = live.c

    def run(name, flag, tries=8):
        for _ in range(tries):
            out = c._execute("quest", json.dumps({"name": name, "auto_trainers": True}))
            if live.r.read_flag(flag):
                return out
            if live.r.detect_context().name == "IN_BATTLE":
                c._auto_fight()
        return out
    c._execute("go_to", json.dumps({"destination": "Celadon City"}))
    live.fly_to("cerulean city", badges=0xFF)
    live.strong_lead(level=60)
    live.patch_mon(0, moves=[75, 15, 33, 22], pps=[25, 30, 35, 25])
    for f in (0x23F, 0x03B, 0x663):                                    # TM28 not yet returned; the grunt present and unbeaten
        live.set_flag(f, False)
    count = live.r.count_item
    live.r.count_item = lambda i: 0 if i == 316 else count(i)          # the fixture already carries a TM28
    assert live.r.read_flag(0x23F) is False
    out = run("dig", 0x23F)
    live.r.count_item = count
    assert live.r.read_flag(0x23F), out
    live.fly_to("saffron city", badges=0xFF, flags=(0x2A6, 0x23C, 0x250))
    live.strong_lead(level=60)
    live.patch_mon(0, moves=[75, 15, 33, 22], pps=[25, 30, 35, 25])
    assert "Choose: quest('hitmon lee') or quest('hitmon chan')" in c._execute("quest", json.dumps({"name": "hitmon"}))      # the code never picks for the model
    assert not live.r.read_flag(0x278)
    out = run("hitmon chan nonick", 0x278, 10)
    assert live.r.read_flag(0x278) and "Hitmonchan" in out, out
    assert set(live.nicknames_of(107)) == {"HITMONCHAN"}, live.nicknames_of(107)           # the Dojo sets its flag BEFORE it asks about a nickname
    c._execute("go_to", json.dumps({"destination": "Saffron City", "force": True}))        # out of the Dojo: Fly works outdoors only
    live.fly_to("pewter city", badges=0xFF)
    live.set_money(2000)
    money = live.r.read_money()
    out = run("magikarp nonick", 0x249)
    assert live.r.read_flag(0x249) and live.r.read_money() == money - 500, out
    assert "MAGIKARP" in live.nicknames_of(129) and "AAAAAAAA" not in live.nicknames_of(129), live.nicknames_of(129)


def test_oak_aides_give_the_itemfinder_and_the_exp_share_for_species_caught(live):
    """quest('itemfinder') / quest('exp_share') on the real ROM (#275): the Route 11 gatehouse aide wants 30 species CAUGHT (told how many more when short), the Route 15
    one wants 50 and the Exp. Share ends up on the Pokémon that lags. The game counts a species caught only when its owned bit and all three seen arrays agree
    (live.set_dex stages all four)."""
    import pytest
    live.load("celadon_gym_door")
    if live.r.read_current_map() != (10, 16):
        pytest.skip("fixture is not at the Celadon gym door")
    c = live.c
    c._execute("go_to", json.dumps({"destination": "Celadon City"}))
    live.fly_to("vermilion city", badges=0xFF)
    live.patch_mon(0, moves=[75, 15, 33, 22], pps=[25, 30, 35, 25])
    live.defeat_all_trainers()
    live.set_dex(12)
    assert "caught 12" in c._execute("quest", json.dumps({"name": "itemfinder"}))
    live.set_dex(31)
    for _ in range(10):
        out = c._execute("quest", json.dumps({"name": "itemfinder", "auto_trainers": True}))
        if live.r.read_flag(0x252):
            break
        if live.r.detect_context().name == "IN_BATTLE":
            c._auto_fight()
    assert live.r.read_flag(0x252), out                                                   # FLAG_GOT_ITEMFINDER
    for _ in range(6):                                                                    # out of the gatehouse: Fly works outdoors only
        c._execute("go_to", json.dumps({"destination": "Vermilion City", "force": True}))
        if live.r.detect_context().name == "IN_BATTLE":
            c._auto_fight()
        elif tuple(live.r.read_current_map()) == (3, 5):
            break
    live.fly_to("fuchsia city", badges=0xFF)
    live.set_dex(52)
    live.set_flag(0x253)
    for _ in range(10):
        out = c._execute("quest", json.dumps({"name": "exp_share", "auto_trainers": True}))
        if live.r.read_flag(0x256):
            break
        if live.r.detect_context().name == "IN_BATTLE":
            c._auto_fight()
    assert live.r.read_flag(0x256), out                                                   # FLAG_GOT_EXP_SHARE_FROM_OAKS_AIDE
    party = live.r.read_party()
    holder = next(p for p in party if p.held_item == 182)
    assert holder.level == min(p.level for p in party)                                    # the one that lags behind


def test_pick_up_items_collects_the_worthwhile_hidden_items_on_route_9(live):
    """pick_up_items on Route 9 (#276): the Ether at (15,7) and the Rare Candy at (63,2) are hidden tiles — walk beside each, FACE it (a 3-frame press turns; a tap would step
    onto the walkable tile and A there does nothing) and press A. The Itemfinder is not needed once the tile is known; collected tiles are not walked to again."""
    import pytest
    live.load("celadon_gym_door")
    if live.r.read_current_map() != (10, 16):
        pytest.skip("fixture is not at the Celadon gym door")
    c = live.c
    c._execute("go_to", json.dumps({"destination": "Celadon City"}))
    live.fly_to("cerulean city", badges=0xFF)
    live.patch_mon(0, moves=[75, 15, 33, 22], pps=[25, 30, 35, 25])
    for _ in range(10):
        c._execute("go_to", json.dumps({"destination": "Route 9", "force": True}))
        if live.r.detect_context().name == "IN_BATTLE":
            c._auto_fight()
        elif tuple(live.r.read_current_map()) == (3, 27):
            break
    live.defeat_all_trainers()
    before = dict(live.r.read_bag())
    out = ""
    for _ in range(4):
        out += c._execute("pick_up_items", json.dumps({}))
        if live.r.detect_context().name == "IN_BATTLE":
            c._auto_fight()
    after = live.r.read_bag()
    assert after.get(34, 0) == before.get(34, 0) + 1 and after.get(68, 0) == before.get(68, 0) + 1, (out, after)       # an Ether and a Rare Candy
    assert {"3/27/15/7", "3/27/63/2"} <= set(c.ltm.data["hidden_taken"])
    assert "No item balls visible" in c._execute("pick_up_items", json.dumps({}))                                      # nothing left to walk to


def test_rod_and_bike_quests_collect_the_key_items(live):
    """quest('old_rod') (Vermilion house 1), quest('bike') (the Fan Club chairman's voucher, then the Cerulean Bike Shop) and quest('good_rod') (Fuchsia house 2)
    on the real ROM (#269); each is a talk with 'Do you like to fish?' / the story → YES."""
    import pytest
    live.load("celadon_gym_door")
    if live.r.read_current_map() != (10, 16):
        pytest.skip("fixture is not at the Celadon gym door")
    c = live.c

    def run(name, flag, tries=10):
        out = ""
        for _ in range(tries):
            out = c._execute("quest", json.dumps({"name": name, "auto_trainers": True}))
            if live.r.read_flag(flag):
                return out
            if live.r.detect_context().name == "IN_BATTLE":
                c._auto_fight()
        return out

    def outside(town_map, town):
        for _ in range(8):
            c._execute("go_to", json.dumps({"destination": town, "force": True}))
            if live.r.detect_context().name == "IN_BATTLE":
                c._auto_fight()
            elif tuple(live.r.read_current_map()) == town_map:
                return
    c._execute("go_to", json.dumps({"destination": "Celadon City"}))
    live.fly_to("vermilion city", badges=0xFF)
    live.patch_mon(0, moves=[75, 15, 33, 22], pps=[25, 30, 35, 25])
    live.defeat_all_trainers()
    assert live.r.read_flag(0x240) or "Old Rod" in run("old_rod", 0x240)
    assert live.r.read_flag(0x240) and 262 in live.r.read_key_items()
    outside((3, 5), "Vermilion City")
    out = run("bike", 0x271, 12)
    assert live.r.read_flag(0x241) and live.r.read_flag(0x271) and 360 in live.r.read_key_items(), out        # voucher, then the Bicycle
    for _ in range(6):                                                                                       # out of the shop: Fly works outdoors only
        c._execute("go_to", json.dumps({"destination": "Cerulean City", "force": True}))
        if live.r.detect_context().name == "IN_BATTLE":
            c._auto_fight()
        elif tuple(live.r.read_current_map()) == (3, 3):
            break
    live.fly_to("fuchsia city", badges=0xFF)
    out = run("good_rod", 0x244)
    assert live.r.read_flag(0x244) and 263 in live.r.read_key_items(), out


def test_fish_hooks_a_wild_pokemon_and_the_bicycle_mounts_and_dismounts(live):
    """fish() on the real ROM (#269): from a Vermilion shore the Old Rod is cast from the Bag (Key Items → rod → USE) and A is pressed through the cast — ignored during
    the dots, landing in the bite window — until a wild Pokémon is on the hook (a battle) or 'not even a nibble'. use_item('Bicycle') flips gPlayerAvatar's bike flag and
    walk_to gets off the bike first (a bike covers two tiles per press and overshot targets into doors)."""
    import pytest
    live.load("celadon_gym_door")
    if live.r.read_current_map() != (10, 16):
        pytest.skip("fixture is not at the Celadon gym door")
    c = live.c
    c._execute("go_to", json.dumps({"destination": "Celadon City"}))
    live.fly_to("vermilion city", badges=0xFF)
    live.give_key_item(262)
    live.give_key_item(360)
    hooked = False
    for _ in range(12):
        out = c._execute("fish", json.dumps({"casts": 4}))
        if live.r.detect_context().name == "IN_BATTLE":
            hooked = True
            assert "on the hook" in out, out
            break
        assert "no bite" in out, out
    assert hooked, "twelve rounds of four casts never hooked anything"
    c._auto_fight()
    live.m.tick(60)
    assert live.r.detect_context().name == "OVERWORLD"
    assert not live.r.is_biking()
    assert "riding the Bicycle" in c._execute("use_item", json.dumps({"item": "Bicycle"})) and live.r.is_biking()
    px, py = live.r.read_player_pos()
    c._walk_to(px, py + 1) if False else c._walk_to(px - 1, py)                          # any adjacent walk: it must dismount first
    assert not live.r.is_biking()


def test_move_tutor_teaches_substitute_into_a_free_slot_and_over_a_forgotten_move(live):
    """tutor('Substitute') on the real ROM (#274): the Fuchsia City tutor (a Bug Catcher at (15,11)) — talk, YES, YES, the party screen, and for a Pokémon with four moves the
    summary screen to forget one. Free slot: Venusaur just learns it; full moveset: Pidgeotto replaces a status move (not an HM, not its last attack). The lesson is one-time."""
    import pytest
    live.load("celadon_gym_door")
    if live.r.read_current_map() != (10, 16):
        pytest.skip("fixture is not at the Celadon gym door")
    c = live.c
    c._execute("go_to", json.dumps({"destination": "Celadon City"}))
    live.fly_to("fuchsia city", badges=0xFF)
    live.defeat_all_trainers()
    out = c._execute("tutor", json.dumps({"move": "Substitute", "pokemon": "Venusaur"}))
    assert "learned Substitute" in out and live.r.read_flag(0x2C8), out
    assert "Substitute" in live.r.read_party()[0].move_names
    assert "already taught Substitute" in c._execute("tutor", json.dumps({"move": "Substitute"}))                # one-time
    live.set_flag(0x2C8, False)                                                                                    # second Pokémon, the full-moveset path
    out = c._execute("tutor", json.dumps({"move": "Substitute", "pokemon": "Pidgeotto"}))
    pidgeotto = next(p for p in live.r.read_party() if p.species_name == "Pidgeotto")
    assert "learned Substitute" in out and "forgetting" in out, out
    assert "Substitute" in pidgeotto.move_names and len([m for m in pidgeotto.move_names if m]) == 4


def test_quest_brock_travels_to_the_gym_and_challenges_the_leader(live):
    """quest('brock') on the real ROM (#260): from Pewter City it walks into the Gym, gives the once-only lopsided-team warning, then challenges the Gym trainer and Brock (the
    fights are played by the test like the model would) — and the badge flips the beat to done. The parcel counts as delivered from FLAG_SYS_POKEDEX_GET (a save from after the
    parcel has no milestone, which used to block every gym beat)."""
    import pytest
    live.load("celadon_gym_door")
    if live.r.read_current_map() != (10, 16):
        pytest.skip("fixture is not at the Celadon gym door")
    c = live.c
    for _ in range(6):
        c._execute("go_to", json.dumps({"destination": "Celadon City", "force": True}))
        if live.r.detect_context().name == "IN_BATTLE":
            c._auto_fight()
        elif tuple(live.r.read_current_map()) == (3, 6):
            break
    live.fly_to("pewter city", badges=0xFF)
    live.set_badges(0)
    for f in (0x500 + 414, 0x4B0, 0x500 + 142, 0x820):             # Brock and the Camper not yet beaten; FLAG_DEFEATED_BROCK and FLAG_BADGE01_GET clear
        live.set_flag(f, False)
    live.strong_lead(level=30, exp=27000)
    live.patch_mon(0, moves=[75, 22, 33, 0], pps=[25, 25, 35, 0])
    assert c._story()["brock"] == "next"
    first = c._execute("quest", json.dumps({"name": "brock"}))
    assert tuple(live.r.read_current_map()) == (6, 2) and "lopsided" in first, first
    out = ""
    for _ in range(14):
        if live.r.detect_context().name == "IN_BATTLE":
            c._auto_fight()
            continue
        live.boost_party()
        out = c._execute("quest", json.dumps({"name": "brock"}))
        if live.r.read_badges()[1] & 1:
            break
    assert live.r.read_badges()[1] & 1, out
    assert "already done" in c._execute("quest", json.dumps({"name": "brock"}))


def test_team_report_carries_the_dex_plan_line(live):
    """team_report (#266) ends with the Pokédex line: the caught count from the game's own dex bits and the easiest next catches with where / how."""
    import pytest
    live.load("celadon_gym_door")
    if live.r.read_current_map() != (10, 16):
        pytest.skip("fixture is not at the Celadon gym door")
    live.set_dex(19)
    out = live.c._execute("team_report", json.dumps({}))
    line = next(ln for ln in out.splitlines() if ln.startswith("DEX:"))
    assert line.startswith("DEX: 19/151 caught. Easiest next: ") and "wild:" in line, line
    live.set_dex(151)
    assert "DEX: all 151 Kanto species caught." in live.c._execute("team_report", json.dumps({}))


def test_team_report_and_readiness_name_the_missing_thunderbolt_for_a_raichu(live):
    """The move plan (knowledge.move_plan) on the real ROM: a Raichu that never met Thunderbolt gets the Game Corner TM named in team_report, with its price when the coins are short
    and as a readiness line (stable text) once the Coin Case holds enough — read from the game's own Coin Case / TM Case / tutor flags, not from the test."""
    import pytest
    live.load("celadon_gym_door")
    if live.r.read_current_map() != (10, 16):
        pytest.skip("fixture is not at the Celadon gym door")
    live.patch_mon(0, species=26, level=40, moves=[84, 98, 102, 70])         # Raichu: Thunder Shock, Quick Attack, Mimic, Strength
    live.set_flag(0x243)                                                       # the Coin Case (the fixture predates it)
    live.set_coins(1200)
    out = live.c._execute("team_report", json.dumps({}))
    assert "Move plan" in out and "Thunderbolt" in out and "TM24 costs 4000 coins" in out and "2800 more" in out, out
    from agent.move_plan_io import plan_inputs
    from knowledge.move_plan import nudge
    assert nudge(live.r.read_party(), **plan_inputs(live.r)) == ""          # not affordable yet
    live.set_coins(4300)
    line = nudge(live.r.read_party(), **plan_inputs(live.r))
    assert "Thunderbolt" in line and "shop(item='TM24')" in line, line
    live.set_coins(4400)
    assert nudge(live.r.read_party(), **plan_inputs(live.r)) == line        # no coin count in the text: the observation must not churn per spin


def test_snorlax_is_a_one_shot_the_model_plays_with_a_saved_state(live):
    """quest('snorlax') on the real ROM (#272): the Route 12 Snorlax fight is NOT played by the autopilot (it would knock it out); the battle is handed to the model with the
    ONE-SHOT protocol (gentlest move, never KO) and the battle-start state saved in slot 9 — hitting it and load_state(9) restores its full HP."""
    import pytest
    from types import SimpleNamespace as NS
    from agent.observation import _one_shot
    live.load("celadon_gym_door")
    if live.r.read_current_map() != (10, 16):
        pytest.skip("fixture is not at the Celadon gym door")
    c = live.c
    for _ in range(6):
        c._execute("go_to", json.dumps({"destination": "Celadon City", "force": True}))
        if live.r.detect_context().name == "IN_BATTLE":
            c._auto_fight()
        elif tuple(live.r.read_current_map()) == (3, 6):
            break
    live.fly_to("lavender town", flags=(0x23C, 0x23D), key_items=(350,))
    live.give_item(2, 5)
    foe = None
    for _ in range(14):
        c._execute("quest", json.dumps({"name": "snorlax", "auto_trainers": False}))
        if live.r.detect_context().name == "IN_BATTLE":
            foe = live.r.read_enemy_lead()
            if foe and foe.species_id == 143:
                break
            c._auto_fight()                                              # the Route 12 trainers on the way
    assert foe and foe.species_id == 143 and foe.current_hp == foe.max_hp, "the Snorlax fight was not handed to the model"
    _ids, names, pp = live.r.read_active_battle_moves()
    t = NS(run=NS(), map_key=tuple(live.r.read_current_map()), reader=live.r)
    text = _one_shot(t, foe, list(names), list(pp))
    assert "ONE-SHOT: Snorlax" in text and "load_state(9)" in text and t.run.one_shot_saved == (143, (3, 30)), text
    c._use_move(next(n for n in names if n))
    assert live.r.read_active_battle_moves()[2][0] == pp[0] - 1, "no turn was played"      # not the foe's HP: Snorlax can Rest the hit away (its Chesto Berry wakes it)
    assert live.m.load_state(9)
    live.m.tick(30)
    assert live.r.read_active_battle_moves()[2][0] == pp[0], "load_state(9) did not rewind the turn"
    assert live.r.read_enemy_lead().current_hp == foe.max_hp and live.r.detect_context().name == "IN_BATTLE"


def test_zapdos_quest_surfs_to_the_power_plant_and_hands_the_one_shot_battle_to_the_model(live):
    """quest('zapdos') on the real ROM (#264): go_to routes over Route 10's water (the new Surf region links) to the Power Plant door, walks up to Zapdos, and the L50 legendary fight
    is handed to the model under the one-shot protocol with the battle-start state saved in slot 9."""
    import pytest
    from types import SimpleNamespace as NS
    from agent.observation import _one_shot
    live.load("celadon_gym_door")
    if live.r.read_current_map() != (10, 16):
        pytest.skip("fixture is not at the Celadon gym door")
    live.give_balls()
    c = live.c
    for _ in range(6):
        c._execute("go_to", json.dumps({"destination": "Celadon City", "force": True}))
        if live.r.detect_context().name == "IN_BATTLE":
            c._auto_fight()
        elif tuple(live.r.read_current_map()) == (3, 6):
            break
    live.fly_to("lavender town", flags=(0x23C, 0x23D))
    live.patch_mon(0, moves=[57, 15, 75, 22], pps=[15, 30, 25, 25])        # Surf, Cut, Razor Leaf, Vine Whip
    live.strong_lead(60)                                                     # out-levels the cave wilds, so Max Repel keeps them away
    live.give_item(2, 5)
    live.give_item(84, 30)
    foe = None
    for _ in range(40):
        if live.r.detect_context().name != "IN_BATTLE":
            c._execute("use_item", json.dumps({"item": "Max Repel"}))
        c._execute("quest", json.dumps({"name": "zapdos", "auto_trainers": False}))
        if live.r.detect_context().name == "IN_BATTLE":
            foe = live.r.read_enemy_lead()
            if foe and foe.species_id == 145:
                break
            c._auto_fight()                                                  # Rock Tunnel / Route 10 trainers and wilds on the way
    assert foe and foe.species_id == 145 and foe.current_hp == foe.max_hp, "the Zapdos fight was not handed to the model"
    assert tuple(live.r.read_current_map()) == (1, 95)
    _ids, names, pp = live.r.read_active_battle_moves()
    t = NS(run=NS(), map_key=(1, 95), reader=live.r)
    text = _one_shot(t, foe, list(names), list(pp))
    assert "ONE-SHOT: Zapdos" in text and "load_state(9)" in text and t.run.one_shot_saved == (145, (1, 95)), text
    live.give_balls()
    out = c._execute("flee_battle", "{}")                                            # asked straight from the hand-off: running would lose it for good
    assert "Not fleeing" in out and live.r.detect_context().name == "IN_BATTLE" and live.r.read_enemy_lead().species_id == 145, out


def test_articuno_quest_drops_the_b3f_boulders_stops_the_current_and_hands_over_the_fight(live):
    """quest('articuno') on the real ROM (#264): from Fuchsia it surfs Route 19/20, walks the Seafoam floors to B3F's boulder room, pushes two boulders through the holes (B4F's reveal
    flags clear), re-enters B4F where the current has stopped, surfs to the platform and starts the L50 Articuno fight under the one-shot protocol."""
    import pytest
    from types import SimpleNamespace as NS
    from agent.observation import _one_shot
    from knowledge import seafoam_data as sd
    live.load("celadon_gym_door")
    if live.r.read_current_map() != (10, 16):
        pytest.skip("fixture is not at the Celadon gym door")
    live.give_balls()
    c = live.c
    for _ in range(6):
        c._execute("go_to", json.dumps({"destination": "Celadon City", "force": True}))
        if live.r.detect_context().name == "IN_BATTLE":
            c._auto_fight()
        elif tuple(live.r.read_current_map()) == (3, 6):
            break
    live.fly_to("fuchsia city")
    live.patch_mon(0, moves=[57, 70, 75, 22], pps=[15, 15, 25, 25])        # Surf, Strength, Razor Leaf, Vine Whip
    live.strong_lead(60)
    live.give_item(2, 5)
    live.give_item(84, 30)
    foe, trace = None, []
    for _ in range(200):
        if live.r.detect_context().name != "IN_BATTLE":
            c._execute("use_item", json.dumps({"item": "Max Repel"}))
        out = c._execute("quest", json.dumps({"name": "articuno", "auto_trainers": False}))
        trace.append((tuple(live.r.read_current_map()), tuple(live.r.read_player_pos()), str(out)[:90]))
        if len(trace) > 12 and len({t[:2] for t in trace[-6:]}) == 1:
            break                                                            # the same spot six calls running: stuck, fail with the trace instead of grinding on
        if live.r.detect_context().name == "IN_BATTLE":
            foe = live.r.read_enemy_lead()
            if foe and foe.species_id == 144:
                break
            c._auto_fight()
    assert foe and foe.species_id == 144 and foe.current_hp == foe.max_hp, f"the Articuno fight was not handed to the model; last steps: {trace[-4:]}"
    assert tuple(live.r.read_current_map()) == (1, 87) and live.r.read_flag(sd.STOPPED_FLAG_B4F)
    _ids, names, pp = live.r.read_active_battle_moves()
    t = NS(run=NS(), map_key=(1, 87), reader=live.r)
    text = _one_shot(t, foe, list(names), list(pp))
    assert "ONE-SHOT: Articuno" in text and "load_state(9)" in text and t.run.one_shot_saved == (144, (1, 87)), text


def test_surf_on_seafoam_b4f_walks_straight_to_the_elevation_3_shore(live):
    """A watched run lost quest('articuno') on B4F's island: the game only offers Surf from elevation 3, and Surf walked to the six nearest shores (all elevation 4) to press A at each
    before trying the stairs down to the water, so a wild battle restarted the lap every time."""
    live.load("seafoam_b4f_stopped")
    assert tuple(live.r.read_current_map()) == (1, 87) and tuple(live.r.read_player_pos()) == (11, 7)
    live.patch_mon(0, moves=[57, 70, 75, 22], pps=[15, 15, 25, 25])
    live.set_badges(0b11111111)
    c = live.c
    targets, walk = [], c._walk_to
    def spy(x, y):
        targets.append((x, y))
        return walk(x, y)
    c._walk_to = spy
    try:
        for seed in range(4):                                               # a wild battle on the way is fine; pacing raised shores is not
            out = c._execute("use_hm", json.dumps({"move": "Surf"}))
            if live.r.detect_context() != GameContext.IN_BATTLE:
                break
            c._execute("flee_battle", "{}")
    finally:
        del c._walk_to
    assert c._surfing(), out
    c.tilemap.refresh()
    c.tilemap.passable_grid()
    raised = [t for t in targets if c.tilemap.read_tile(*t).elevation == 4]
    assert not raised, f"walked to shores Surf cannot start from: {raised}"


def test_a_long_walk_uses_a_max_repel_and_looking_for_encounters_walks_it_off(live, monkeypatch):
    """go_to through outgrown grass uses a Max Repel by itself (and arrives, "wore off" message or not); travel started by a skill does not; a grind or hunt first paces the Repel out."""
    live.load("post_hof_played")
    assert tuple(live.r.read_current_map()) == (3, 0)
    live.give_item(84, 5)
    live.defeat_all_trainers()
    c, steps = live.c, lambda: live.r.read_var(0x4020)
    monkeypatch.setattr(type(c), "_fly_ahead", lambda self, destination: "")   # this is about the walk
    monkeypatch.setattr(type(c), "_readiness", lambda self: [])
    had = live.r.read_bag().get(84, 0)
    c._go_to("Viridian City", mode="flee")
    assert live.r.read_bag().get(84, 0) == had and steps() == 0, "a skill's own travel used a Repel"
    live.load("post_hof_played")
    live.give_item(84, 5)
    live.defeat_all_trainers()
    had = live.r.read_bag().get(84, 0)
    out = c._execute("go_to", json.dumps({"destination": "Viridian City"}))
    assert "Used a Max Repel" in out and tuple(live.r.read_current_map()) == (3, 1), out
    assert live.r.read_bag().get(84, 0) == had - 1 and 0 < steps() < 250
    live.set_var(0x4020, 12)                                               # about to run out, mid-route
    for _ in range(6):
        out = c._execute("go_to", json.dumps({"destination": "Pallet Town"}))
        if live.r.detect_context() == GameContext.IN_BATTLE:               # the Repel is gone by now, so the grass is live again
            c._execute("flee_battle", "{}")
        elif tuple(live.r.read_current_map()) == (3, 0):
            break
    assert tuple(live.r.read_current_map()) == (3, 0) and steps() < 12, out
    live.set_var(0x4020, 60)
    c._wear_off_repel()
    assert steps() == 0 or live.r.detect_context() == GameContext.IN_BATTLE


def _outdoors_at_celadon(live):
    import pytest
    live.load("celadon_gym_door")
    if live.r.read_current_map() != (10, 16):
        pytest.skip("fixture is not at the Celadon gym door")
    for _ in range(6):
        live.c._execute("go_to", json.dumps({"destination": "Celadon City", "force": True}))
        if live.r.detect_context().name == "IN_BATTLE":
            live.c._auto_fight()
        elif tuple(live.r.read_current_map()) == (3, 6):
            break


def test_rename_pokemon_changes_a_nickname_at_the_name_rater(live):
    """rename_pokemon on the real ROM (#277): travel to Lavender's Name Rater, answer his two Yes/No boxes, pick the party slot, type the new name on the keyboard."""
    _outdoors_at_celadon(live)
    live.fly_to("lavender town")
    party = live.r.read_party()
    who = party[1].species_name
    out = live.c._execute("rename_pokemon", json.dumps({"pokemon": who, "nickname": "Zippy"}))
    assert live.r.read_party()[1].nickname == "Zippy", out
    assert "Zippy" in out and live.r.detect_context().name == "OVERWORLD"


def test_daycare_takes_a_pokemon_and_gives_it_back_for_a_fee(live):
    """daycare on the real ROM (#277): deposit the second party member at the Route 5 Day Care, walk a little, withdraw it — the party count and the money follow."""
    _outdoors_at_celadon(live)
    from knowledge.story_beats import SS_TICKET
    live.fly_to("cerulean city", flags=(0x234,), key_items=(SS_TICKET,))        # the S.S. Ticket moves the Slowbro that blocks Cerulean's south exit
    live.patch_mon(0, moves=[15, 75, 22, 33], pps=[30, 25, 25, 35])           # Cut: a tree stands in the gap of Cerulean's south wall
    live.set_money(5000)
    n0 = len(live.r.read_party())
    who = live.r.read_party()[1].species_name
    out = live.c._execute("daycare", json.dumps({"action": "deposit", "pokemon": who}))
    assert len(live.r.read_party()) == n0 - 1, out
    out = live.c._execute("daycare", json.dumps({"action": "withdraw"}))
    assert len(live.r.read_party()) == n0 and live.r.read_money() < 5000, out


def test_quest_copycat_buys_the_poke_doll_and_learns_mimic(live):
    """quest('copycat') on the real ROM (#278): the bag has no Poké Doll, so it buys one at the Celadon Dept. Store 2F, walks to Saffron's Copycat and the party learns Mimic (one-time)."""
    _outdoors_at_celadon(live)
    live.fly_to("saffron city", flags=(0x2A6, 0x03E))                           # FLAG_GOT_TEA (the gate guards let you through) + the Saffron Rockets gone (Silph Co. cleared)
    live.defeat_all_trainers()
    live.set_money(9000)
    assert not live.r.count_item(80) and not live.r.read_flag(0x2CD)
    out = ""
    for _ in range(8):
        out = live.c._execute("quest", json.dumps({"name": "copycat", "auto_trainers": True}))
        if live.r.read_flag(0x2CD) or live.r.detect_context().name != "OVERWORLD":
            if live.r.detect_context().name == "IN_BATTLE":
                live.c._auto_fight()
                continue
            break
    assert live.r.read_flag(0x2CD), out
    assert any("Mimic" in (p.move_names or []) for p in live.r.read_party()), out
    assert "already done" in live.c._execute("quest", json.dumps({"name": "copycat"}))                       # the chain marks it done by the tutor's flag


def test_new_game_quest_plays_the_intro_picks_the_starter_and_delivers_the_parcel(tmp_path, monkeypatch):
    """quest('new_game') on the real ROM from the TITLE SCREEN of a blank cartridge (#260): the controls pages and Oak's speech, BOY, the player's and the rival's names on the keyboard, the bedroom, Oak's
    intercept at Route 1, the lab, Squirtle, the rival's battle (played on autopilot here, as the model would), Viridian's Mart (the parcel), and Oak (the Pokédex + the Poké Balls)."""
    import pytest
    from game.constants import GEN3_CHARSET, Addr
    from live.conftest import ROM
    if not ROM.exists():
        pytest.skip(f"ROM not found at {ROM}")
    try:
        import game.mgba_core  # noqa: F401   (needs the compiled binding)
    except Exception as e:
        pytest.skip(f"native binding unavailable: {e}")
    import config
    import main
    for k, v in ("STARTER", "squirtle"), ("PLAYER_NAME", ""), ("RIVAL_NAME", "gary"):               # .env chooses the starter and the rival; the model still picks its own name (and the nickname)
        monkeypatch.setattr(config, k, v)
    link = tmp_path / "blank.gba"
    link.symlink_to(ROM)                                           # a ROM path with no sibling .sav: the cartridge is blank, the title shows no Continue
    rt = main.build_runtime(new_game=True, rom_path=str(link), ltm_path=str(tmp_path / "ltm.json"), journal_path=str(tmp_path / "j.jsonl"), verbose=False)
    assert rt is not None
    c, r, m = rt.client, rt.reader, rt.mgba
    assert m.read8(Addr.MAP_BANK) == 0 and not r.read_party()          # still at the title
    walks = []                                                         # every walk_to made in Oak's lab: leaving it before the starter is chosen used to cost 13 attempts (~112 presses)
    real_walk = c._walk_to

    def counting_walk(tx, ty):
        if tuple(r.read_current_map()) == (4, 3) and not r.read_party():
            walks.append((tx, ty))
        return real_walk(tx, ty)
    c._walk_to = counting_walk
    asked = c._execute("quest", json.dumps({"name": "new_game"}))
    assert "yours to make" in asked and "YOUR name" in asked and "STARTER" not in asked and "RIVAL's name" not in asked, asked      # only what .env left open
    assert "name=<YOU>" in asked and "<starter>" not in asked and m.read8(Addr.MAP_BANK) == 0 and not r.read_party()                  # ... and no button was pressed
    out = ""
    for _ in range(40):
        if r.detect_context().name == "IN_BATTLE":
            c._auto_fight()
            continue
        out = c._execute("quest", json.dumps({"name": "new_game name=kyle"}))
        if "give a nickname" in out:                                   # .env chose the starter and the names, but the nickname is still the model's (a watched run's .env Charmander stayed CHARMANDER)
            c._execute("answer_prompt", json.dumps({"answer": "yes"}))
            c._execute("enter_name", json.dumps({"name": "Torch"}))
            continue
        if r.read_flag(0x829):
            break
    assert r.read_flag(0x829) and "delivered" in out, out                                          # FLAG_SYS_POKEDEX_GET
    assert r.read_party()[0].species_name == "Squirtle" and r.read_party()[0].nickname == "Torch" and 349 not in r.read_key_items()          # the parcel was handed over
    assert len(walks) <= 3 and all(y <= 6 for _x, y in walks), walks                               # only the walk to the starter's ball: nobody tried the door Oak's script blocks
    sb2 = m.read32(Addr.SAVEBLOCK2_PTR)
    assert "".join(GEN3_CHARSET.get(b, "?") for b in m.read_range(sb2, 8) if b != 0xFF) == "KYLE"
    assert c._story()["parcel"] == "done"


def test_new_game_lets_the_model_choose_its_names_starter_and_the_starters_nickname(tmp_path, monkeypatch):
    """The model, not the code, picks its name, its rival's name, the starter and the starter's nickname. quest('new_game') with nothing chosen presses no button and asks; with the choices
    it plays the intro; at the starter's 'Give a nickname?' box it hands the decision back (answer_prompt + enter_name), then carries on to the parcel."""
    import pytest
    from game.constants import GEN3_CHARSET, Addr
    from live.conftest import ROM
    if not ROM.exists():
        pytest.skip(f"ROM not found at {ROM}")
    try:
        import game.mgba_core  # noqa: F401   (needs the compiled binding)
    except Exception as e:
        pytest.skip(f"native binding unavailable: {e}")
    import config
    import main
    for k in ("STARTER", "PLAYER_NAME", "RIVAL_NAME"):                  # nothing in .env chose for the model
        monkeypatch.setattr(config, k, "")
    link = tmp_path / "blank.gba"
    link.symlink_to(ROM)
    rt = main.build_runtime(new_game=True, rom_path=str(link), ltm_path=str(tmp_path / "ltm.json"), journal_path=str(tmp_path / "j.jsonl"), verbose=False)
    assert rt is not None
    c, r, m = rt.client, rt.reader, rt.mgba
    out = c._execute("quest", json.dumps({"name": "new_game"}))
    assert "yours to make" in out and "name=<YOU>" in out, out
    assert m.read8(Addr.MAP_BANK) == 0 and not r.read_party()             # still at the title: nothing was pressed
    named, handed_back = "", 0
    for _ in range(60):
        if r.detect_context().name == "IN_BATTLE":
            if c._hand_back_reason():                                    # a wild Pidgey's Sand Attacks: automatic fighting stops, and the turn is the model's
                handed_back += 1
                c._use_move("Tackle")
            else:
                c._auto_fight()
            continue
        out = c._execute("quest", json.dumps({"name": "new_game squirtle name=ash rival=gary"}))
        if "give a nickname" in out:
            assert "answer_prompt('yes')" in out and "enter_name(" in out, out
            c._execute("answer_prompt", json.dumps({"answer": "yes"}))
            named = c._execute("enter_name", json.dumps({"name": "Sprout"}))
            continue
        if r.read_flag(0x829):
            break
    assert named.startswith("Named"), named
    assert r.read_flag(0x829) and "delivered" in out, out
    assert r.read_party()[0].species_name == "Squirtle" and r.read_party()[0].nickname == "Sprout", r.read_party()[0]
    sb2 = m.read32(Addr.SAVEBLOCK2_PTR)
    assert "".join(GEN3_CHARSET.get(b, "?") for b in m.read_range(sb2, 8) if b != 0xFF) == "ASH"


def test_watched_run_fixes_stale_move_reply_long_nickname_and_switch_outside_a_battle(live):
    """Three fixes from a watched run, on the real ROM: switch_pokemon on the field settles and says where you are (it used to repeat "only for battles"), use_move with a move the
    Pokémon doesn't have lists the real moves with PP, and a catch with a 15-character nickname is shortened instead of refused (no ball thrown, a wasted call)."""
    live.load("threemon")
    out = live.c._execute("switch_pokemon", json.dumps({"target": "Pikachu"}))
    assert "no battle to switch" in out and "reorder_party" in out, out
    assert live.wild_battle(), "no wild battle found"
    out = live.c._execute("use_move", json.dumps({"move": "Hyper Beam"}))
    assert "not a known move" in out and "(PP " in out and "Tackle" in out, out
    got = ""
    for _ in range(3):
        live.set_foe_hp(1)
        got = live.c._execute("catch", json.dumps({"nickname": "Wolfgang Amadeus"}))
        if "Gotcha" in got:
            break
    assert "Gotcha" in got and "shortened to 'Wolfgang'" in got, got
    assert any(p.nickname == "Wolfgang" for p in live.r.read_party()), [p.nickname for p in live.r.read_party()]


def test_pc_recovers_from_a_failed_open_and_a_failure_saves_a_real_screenshot(live, tmp_path, monkeypatch):
    """A PC open that reports failure while the storage screen is actually up (what a watched run's PC did, six times): the skill backs out through the real menus, tries again and the
    deposit goes through; and a failure result saves a real frame under the run directory."""
    from memory.run_log import RunLog
    live.load("threemon")
    c = live.c
    real, calls = c._open_pc_once, {"opened": 0}

    def flaky(mode=1):
        err = real(mode)
        if err is None:
            calls["opened"] += 1
            if calls["opened"] == 1:
                return "The PC didn't open the storage screen."        # the first open succeeds for real, but is reported as a failure
        return err
    monkeypatch.setattr(c, "_open_pc_once", flaky)
    out = _pc(live, "pc_deposit", pokemon="Pikachu")
    assert out.startswith("Deposited") and calls["opened"] == 2, (out, calls)
    assert live.r.detect_context() == GameContext.OVERWORLD and len(live.r.read_party()) == 2
    old_log = c.run_log
    c.run_log = RunLog(tmp_path / "runs")
    try:
        rel = c._failure_shot("pc", "The PC didn't open the storage screen.")
        shot = c.run_log.dir / rel
        assert rel.startswith("shots/") and shot.exists() and shot.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    finally:
        c.run_log = old_log


def test_swap_with_a_full_party_deposits_first_then_withdraws(live):
    """A watched run's stuck PC: with six in the party the storage menu was never steered off WITHDRAW ('Can't take any more POKéMON.', forever). The swap must deposit one, then withdraw."""
    live.load("fullparty")
    before = [p.species_name for p in live.r.read_party()]
    assert len(before) == 6 and any(b["species_name"] == "Sandshrew" for b in live.r.read_boxes()), before
    out = _pc(live, "pc", action="swap", pokemon="1", box_pokemon="Sandshrew")
    after = [p.species_name for p in live.r.read_party()]
    assert out.startswith("Deposited") and "Withdrew" in out and live.r.detect_context() == GameContext.OVERWORLD, out
    assert len(after) == 6 and "Sandshrew" in after and "Zubat" not in after, (out, after)
    assert any(b["species_name"] == "Zubat" for b in live.r.read_boxes())


def test_a_move_disabled_during_the_previous_turn_is_caught_at_the_move_menu_not_after_a_long_stall(live):
    """A watched run: the foe's Disable landed after use_move's pre-flight read, so use_move re-committed the dead move through 60 text rounds (2.5 min of game time, then the watchdog).
    Simulate the missed pre-flight on the Disabled fixture: the move-menu re-check answers at once."""
    live.load("disabled")
    if live.r.detect_context() != GameContext.IN_BATTLE:
        import pytest
        pytest.skip("fixture is not mid-battle")
    real, calls = live.r.read_disabled_move, {"n": 0}

    def miss_once(battler=0):
        calls["n"] += 1
        return (0, 0) if calls["n"] == 1 else real(battler)
    live.r.read_disabled_move = miss_once
    try:
        out = live.c._use_move("Tackle")
    finally:
        live.r.read_disabled_move = real
    assert "DISABLED" in out and "Growl" in out and calls["n"] >= 2, (out, calls)


def test_a_ghost_battle_refuses_the_ball_and_the_observation_says_so(live):
    """Pokémon Tower's ghost Marowak (BATTLE_TYPE_GHOST, 1 << 15) dodges every ball: a watched run threw 18 at it. Set the flag on a real wild battle: catch() refuses without throwing, the bag is
    untouched, and the battle advice says not to catch."""
    from game.constants import Addr
    live.load("threemon")
    assert live.wild_battle(), "no wild battle found"
    balls = live.c._ball_count()
    live.m.write32(Addr.BATTLE_TYPE_FLAGS, live.m.read32(Addr.BATTLE_TYPE_FLAGS) | Addr.BATTLE_TYPE_GHOST)
    out = live.c._catch("Bonehead")
    assert "ghost Marowak" in out and "can't be caught" in out, out
    assert live.c._ball_count() == balls and live.r.detect_context() == GameContext.IN_BATTLE


def test_go_to_fuchsia_walks_the_land_route_over_route_12s_awake_snorlax(live):
    """Watched runs 163742 / 172153: the planner saw the Snorlax's square as a wall, planned a sea trip via Pallet and answered "Route 21 is open water — you need Surf" about 20 times.
    From Route 16 with the Snorlax awake, go_to('Fuchsia City') now walks Lavender → Route 12 gatehouse → over the Snorlax → Routes 13-15 (wild fights fled, trainers pre-beaten)."""
    live.load("fuchsia_by_land")
    live.defeat_all_trainers()
    assert live.r.read_flag(0x253), "fixture: the Route 12 Snorlax should be awake"
    out = ""
    for _ in range(25):
        if live.r.detect_context() == GameContext.IN_BATTLE:
            live.c._execute("flee_battle", "{}")
            continue
        out = live.c._execute("go_to", json.dumps({"destination": "Fuchsia City"}))
        if "Arrived" in out or "Can't get" in out:
            break
    assert tuple(live.r.read_current_map()) == (3, 7) and "Surf" not in out, out


def test_go_to_fuchsia_with_the_snorlax_asleep_names_the_snorlax_not_surf(live):
    live.load("fuchsia_by_land")
    live.set_flag(0x253, on=False)
    out = live.c._execute("go_to", json.dumps({"destination": "Fuchsia City"}))
    assert ("quest('snorlax')" in out or "quest('snorlax_16')" in out) and "Surf" not in out.split("(Before")[0], out      # from Route 16 the shortest plan is the Cycling Road: its Snorlax is named first


def test_quest_bike_gets_the_voucher_and_the_bicycle_from_where_a_run_stalls_on_fuchsia(live):
    """The Bicycle is the Cycling Road's gate. From Route 16 on foot (no Fly hop), quest('bike') travels to Vermilion's Fan Club for the voucher, on to Cerulean's Bike Shop for the Bicycle
    (key item 360), and go_to('Fuchsia City') still takes the Route 12 land road afterwards."""
    live.load("fuchsia_by_land")
    live.defeat_all_trainers()
    assert not live.r.read_flag(0x271) and not live.r.read_flag(0x241), "fixture: no voucher or Bicycle yet"
    for _ in range(40):
        if live.r.detect_context() == GameContext.IN_BATTLE:
            live.c._execute("flee_battle", "{}")
            continue
        live.c._execute("quest", json.dumps({"name": "bike"}))
        if live.r.read_flag(0x271):
            break
    assert live.r.read_flag(0x241) and live.r.read_flag(0x271) and 360 in live.r.read_key_items()
    out = ""
    for _ in range(30):
        if live.r.detect_context() == GameContext.IN_BATTLE:
            live.c._execute("flee_battle", "{}")
            continue
        out = live.c._execute("go_to", json.dumps({"destination": "Fuchsia City"}))
        if "Arrived" in out or "Can't" in out or "stuck" in out:
            break
    assert tuple(live.r.read_current_map()) == (3, 7), out


def test_quest_snorlax_16_walks_to_the_sleeper_and_hands_the_one_shot_fight_to_the_model(live):
    """#272: Route 16's Snorlax (31,13) — flute, face it from (32,13), YES; the fight is the model's (never the autopilot), and FLAG_HIDE_ROUTE_16_SNORLAX (0x080) is set at once."""
    live.load("fuchsia_by_land")
    live.defeat_all_trainers()
    assert not live.r.read_flag(0x080), "fixture: Route 16's Snorlax should still be asleep"
    out = live.c._execute("quest", json.dumps({"name": "snorlax_16"}))
    assert live.r.detect_context() == GameContext.IN_BATTLE and "Snorlax" in out, out
    assert live.r.read_flag(0x080) and tuple(live.r.read_player_pos()) == (32, 13)


def test_go_to_fuchsia_rides_the_cycling_road_from_celadon_in_one_leg(live):
    """#269: with the Bicycle and Route 16's Snorlax gone, Celadon -> Fuchsia is Route 16's gate house and the Cycling Road (the game puts you on the bike and will not let you off: walk_to used to try the
    dismount and left the Start menu open). One call used to end 'stuck at Route 16 (TRANSITIONING)' and then fall back to the long road through Lavender."""
    live.load("cycling_road")
    live.defeat_all_trainers()
    assert 360 in live.r.read_key_items() and live.r.read_flag(0x080)
    seen, out = set(), ""
    for _ in range(12):
        if live.r.detect_context() == GameContext.IN_BATTLE:
            live.c._execute("flee_battle", "{}")
            continue
        out = live.c._execute("go_to", json.dumps({"destination": "Fuchsia City"}))
        seen.add(tuple(live.r.read_current_map()))
        if "Arrived" in out or "Can't get" in out:
            break
    assert tuple(live.r.read_current_map()) == (3, 7), out
    assert (3, 33) not in seen and (3, 30) not in seen, seen               # not round by Routes 15 / 12


def test_a_sign_the_cycling_road_rolls_the_bike_into_can_be_left(live):
    """A model run sat at Route 17 (12,67) until it was stopped: the bike pushes into the TRAINER TIPS sign below, so the sign opens again the frame it closes. A and B only page
    through it for ever; advance_dialog, close_menus and every travel tool pressed nothing else."""
    live.load("cycling_road")
    live.defeat_all_trainers()
    assert "Arrived" in live.c._execute("go_to", json.dumps({"destination": "Route 17"}))

    def roll_into_the_sign():
        live.c._execute("walk_to", json.dumps({"x": 12, "y": 62}))
        live.m.tick(120)
        assert live.r.detect_context() == GameContext.DIALOG_OPEN and tuple(live.r.read_player_pos()) == (12, 67)

    for tool in ("advance_dialog", "close_menus"):
        roll_into_the_sign()
        out = live.c._execute(tool, "{}")
        assert live.r.detect_context() == GameContext.OVERWORLD, (tool, out)
    roll_into_the_sign()
    out = live.c._execute("walk_to", json.dumps({"x": 11, "y": 80}))
    assert tuple(live.r.read_player_pos()) == (11, 80), out


def test_shop_item_buys_an_evolution_stone_on_the_dept_store_4f(live):
    """The Celadon Dept. Store's 4F clerk (3,13) sells the elemental stones (¥2100): shop(item='Thunderstone') walks up the stairs, stands across the counter and buys."""
    _fly_to_celadon(live)
    live.set_money(5000)
    had = dict(live.r.read_items_pocket()).get(96, 0)
    out = ""
    for _ in range(10):
        out = live.c._execute("shop", json.dumps({"item": "Thunderstone"}))
        if out.startswith("Bought") or live.r.detect_context() != GameContext.OVERWORLD:
            break
    assert out.startswith("Bought 1× Thunderstone (¥2100)"), out
    assert dict(live.r.read_items_pocket()).get(96) == had + 1 and live.r.read_money() == 2900


def test_shop_restock_buys_the_best_tier_this_mart_sells_and_stocks_up(live):
    """Fuchsia's Mart sells Ultra Balls, Super Potions, Full Heals and Revives: with ¥26,000 and 5 badges the restock is Ultra Balls (not Great), Super Potions, a Full Heal and
    Revive stock and a larger par than the old 10 — and it spends most of the money instead of leaving it."""
    _fly_to_fuchsia(live)
    live.set_badges(0b11111)
    live.c.ltm.data["badges_earned"] = 5
    live.set_money(26000)
    bag0 = dict(live.r.read_bag())
    out = ""
    for _ in range(8):
        out = live.c._execute("shop", "{}")
        if out.startswith("Bought") or live.r.detect_context() != GameContext.OVERWORLD:
            break
    assert out.startswith("Bought"), out
    bag = dict(live.r.read_bag())
    assert bag.get(2, 0) > bag0.get(2, 0) and bag.get(22, 0) > bag0.get(22, 0) and bag.get(23, 0) > bag0.get(23, 0) and bag.get(24, 0) > bag0.get(24, 0), (bag0, bag)
    assert live.r.read_money() < 12000, out


def _count_shuffles(live, fn):
    """Run fn() and return (direction presses, A-B-A reversals of the player's tile): the D / U jitter on stairs and exit mats shows as reversals."""
    calls = []
    m = live.m
    orig_hold, orig_tap = m.hold, m.tap

    def wrap(orig):
        def f(btn, *a, **k):
            out = orig(btn, *a, **k)
            if btn in ("Up", "Down", "Left", "Right"):
                calls.append((tuple(live.r.read_current_map()), tuple(live.r.read_player_pos())))
            return out
        return f
    m.hold, m.tap = wrap(orig_hold), wrap(orig_tap)
    try:
        fn()
    finally:
        m.hold, m.tap = orig_hold, orig_tap
    reversals = sum(1 for i in range(2, len(calls)) if calls[i] == calls[i - 2] and calls[i] != calls[i - 1])
    return len(calls), reversals


def test_the_dept_store_stairs_and_exit_mats_do_not_make_the_walker_shuffle(live):
    """Watched: entering / leaving buildings and changing floors 'jittered' back and forth. Two causes, both in the Celadon Dept. Store: the directional stairs fire on a LEFT / RIGHT press
    while standing on them (walk_to nudged Down first, stepped off, stepped back on — about twenty D / U cycles per floor), and 1F's warp list names wall tiles (1,15) / (3,15) beside the real
    exit mat (2,14), so go_to pressed Down into a wall ~70 times. Up to 4F and back out is now a straight line."""
    live.load("celadon_gym_door")
    live.defeat_all_trainers()
    live.set_money(5000)
    out = {}
    presses, rev = _count_shuffles(live, lambda: out.update(buy=live.c._execute("shop", json.dumps({"item": "Thunderstone"}))))
    assert out["buy"].startswith("Bought 1× Thunderstone"), out
    assert rev <= 12, (presses, rev)
    presses2, rev2 = _count_shuffles(live, lambda: out.update(leave=live.c._execute("go_to", json.dumps({"destination": "Celadon City", "force": True}))))
    assert out["leave"].startswith("Arrived at Celadon City"), out
    assert presses2 < 80 and rev2 <= 4, (presses2, rev2)             # was 259 presses / 70 reversals


def test_a_lingering_learn_state_in_the_battle_menu_does_not_make_the_driver_press_a(live):
    """A watched run: learnMoveState read 1 in the ordinary battle menu, the driver pressed A into FIGHT -> move 1 (Foresight) about 24 times (HP 40 -> 0) and four watchdogs fired.
    Simulate it: arm the driver and plant lms == 1 with a move on offer; nothing may be pressed and the battle must be untouched."""
    live.load("threemon")
    if live.r.detect_context() == GameContext.IN_BATTLE:
        live.c._flee_battle()
        live.m.tick(60)
    live.patch_mon(0, [193, 48, 93, 77], [40, 35, 10, 35], level=24, exp=13900)
    assert live.wild_battle()
    live.m.tick(300)
    live.c._wait_idle()
    live.m.write8(Addr.LEARN_MOVE_STATE, 1)
    live.m.write16(Addr.MOVE_TO_LEARN, 141)                     # Leech Life, which it does not know
    live.c._learn_armed = True
    hp, pp = live.r.read_party()[0].current_hp, live.r.read_active_battle_moves()[2]
    assert live.c._maybe_drive_learn() is None
    assert live.r.read_party()[0].current_hp == hp and live.r.read_active_battle_moves()[2] == pp and live.r.detect_context() == GameContext.IN_BATTLE


def test_the_mansion_statue_press_flips_the_switch_even_when_a_stale_menu_flag_makes_the_dialogue_read_in_menu(live):
    """A chain run stalled on Mansion 3F (12,6): the stale MENU_OPEN flag made the statue's dialogue read IN_MENU, and the driver's choice probe (Down/Up) used up its budget before 'Press it?'.
    From that exact state the press must flip FLAG_POKEMON_MANSION_SWITCH_STATE."""
    live.load("mansion3f_statue")
    assert tuple(live.r.read_current_map()) == (1, 61) and not live.r.read_flag(0x26C)
    assert live.c._press_on_tile((12, 6), "Up", yesno=True, idle=True) is True
    assert live.r.read_flag(0x26C)


def test_travel_from_inside_the_mansion_finds_its_way_out_through_the_statue_switch(live):
    """A chain run looped on heal() at Mansion 1F (25,27): the stairs start in the barrier-walled middle, the exit (8,33) is cut off and the other (34,33) needs the B1F statue pressed first.
    go_to's generic walk knew none of that ('No walkable path'); inside the Mansion it now uses the mansion search to reach whichever exit is open."""
    live.load("mansion1f_stairs")
    assert tuple(live.r.read_current_map()) == (1, 59) and not live.r.read_flag(0x26C)
    out = live.c._go_to("Cinnabar Island", mode="flee")
    assert out.startswith("Arrived"), out
    assert tuple(live.r.read_current_map()) not in {(1, 59), (1, 60), (1, 61), (1, 62)}


def test_running_with_the_shoes_halves_the_frames_and_lands_on_the_same_tiles(live):
    """#269: with FLAG_SYS_B_DASH, walk_to / go_to hold B outdoors (8 frames a tile instead of 16). The same trips with and without the shoes end on the same tiles — through doors, an
    arrow-mat exit and a Pokémon Center — and the outdoor leg takes far fewer frames. Indoors B does nothing, so nothing runs there."""
    frames = {"n": 0}
    orig = live.m.run_frames

    def counted(n):
        frames["n"] += n
        return orig(n)
    live.m.run_frames = counted
    try:
        result = {}
        for shoes in (False, True):
            result[shoes] = []
            for dest in ("Route 11", "Pokemon Center"):
                live.load("vermilion")
                live.defeat_all_trainers()
                live.set_flag(0x82F, shoes)
                frames["n"] = 0
                out = ""
                for _ in range(6):
                    if live.r.detect_context() == GameContext.IN_BATTLE:
                        live.c._execute("flee_battle", "{}")
                        continue
                    out = live.c._execute("go_to", json.dumps({"destination": dest, "force": True}))
                    if "Arrived" in out:
                        break
                result[shoes].append((tuple(live.r.read_current_map()), tuple(live.r.read_player_pos()), frames["n"]))
    finally:
        live.m.run_frames = orig
    for walk, run in zip(result[False], result[True]):
        assert walk[:2] == run[:2], (walk, run)                                  # same arrival tile
    assert result[True][0][2] < result[False][0][2] * 0.65, result               # Vermilion -> Route 11 (all outdoors): about half
    assert result[True][1][2] < result[False][1][2], result


def test_the_exp_share_follows_the_lowest_level_pokemon(live):
    """Adaptive Exp. Share on the real ROM: with one in the Bag the lowest-level Pokémon is given it (Bag -> GIVE -> party); when that Pokémon levels past the others the upkeep TAKES it back (party
    -> ITEM -> TAKE, even for a Pokémon whose sub-menu has field moves in front) and gives it to the new lowest."""
    live.load("threemon")
    if live.r.detect_context() == GameContext.IN_BATTLE:
        live.c._flee_battle()
        live.m.tick(60)
    live.patch_mon(0, [15, 70, 33, 22], [30, 15, 35, 25], level=3, exp=27)                 # Bulbasaur L3 knowing Cut + Strength: the lowest, with field moves in its menu
    live.give_item(182)

    def holder():
        return next((p.species_name for p in live.r.read_party() if p.held_item == 182), None)
    assert "Exp. Share → BULBASAUR L3" in (live.c._maintain_exp_share() or "") and holder() == "Bulbasaur"
    live.patch_mon(0, None, None, level=60, exp=211060)                                    # it outlevels the rest
    note = live.c._maintain_exp_share() or ""
    assert "from BULBASAUR L60" in note and holder() in ("Pikachu", "Caterpie"), (note, holder())
    assert dict(live.r.read_items_pocket()).get(182, 0) == 0 and live.c._maintain_exp_share() is None      # in hand, in the right place: quiet


def test_the_lowest_viable_pokemon_leads_outside_a_gym_and_the_strongest_inside_one(live):
    """The ace led every fight after each grind() (a ~8-level lead that equal XP shares never closed). The travel lead is now the lowest healthy Pokémon near the top; _set_boss_lead puts the
    strongest back in front for a gym leader / Elite Four fight. Real Start -> POKéMON -> SWITCH menus."""
    live.load("threemon")
    if live.r.detect_context() == GameContext.IN_BATTLE:
        live.c._flee_battle()
        live.m.tick(60)
    live.patch_mon(0, None, None, level=24, exp=13824)                                      # Bulbasaur L24: the top
    live.patch_mon(1, None, None, level=15, exp=3375)                                       # Pikachu L15
    live.patch_mon(2, None, None, level=14, exp=2744)                                       # Caterpie L14: the lowest within 12 of the top
    live.heal_hp()
    names = lambda: [p.species_name for p in live.r.read_party()]  # noqa: E731
    live.c._restore_ace_lead()
    assert names()[0] == "Caterpie", names()
    live.c._set_boss_lead()
    assert names()[0] == "Bulbasaur", names()
    live.c._restore_ace_lead()
    assert names()[0] == "Caterpie", names()


def test_fuchsia_to_cinnabar_goes_round_by_pallet_not_into_route_20s_walled_sea(live):
    """A watched run: go_to('Cinnabar Island') surfed Route 19 -> Route 20's east end, answered "Reached the West edge but could not cross" three times (it was the EAST end; collision tiles seal
    the two halves of the sea, the way across is the Seafoam cave) and then looped back round through Lavender, Vermilion and Pallet. The map graph now models the two seas, so the trip goes
    round at once and never enters Route 20."""
    live.load("vermilion")
    live.patch_mon(0, moves=[19, 57, 70, 15], pps=[15, 15, 15, 30])                       # Fly, Surf, Strength, Cut
    live.set_badges(0b11111111)
    for f in (0x897, 0x253, 0x080, 0x23C, 0x23D, 0x2A6):                                   # Fuchsia visited, both Snorlaxes gone, the flute, Tea
        live.set_flag(f)
    assert live.r.read_current_map() == (3, 5)
    out = live.c._execute("fly_to", json.dumps({"town": "Fuchsia"}))
    assert tuple(live.r.read_current_map()) == (3, 7), out
    live.defeat_all_trainers()
    live.strong_lead()
    seen, out = [], ""
    for _ in range(80):
        if live.r.detect_context() == GameContext.IN_BATTLE:
            live.c._execute("flee_battle", "{}")
            if live.r.detect_context() == GameContext.IN_BATTLE:                           # Diglett's Arena Trap: no running
                live.c._auto_fight()
            continue
        out = live.c._execute("go_to", json.dumps({"destination": "Cinnabar Island"}))
        here = tuple(live.r.read_current_map())
        if here not in seen:
            seen.append(here)
        if "Arrived" in out:
            break
    assert tuple(live.r.read_current_map()) == (3, 8) and (3, 38) not in seen and (3, 39) in seen, (seen, out)


def test_leaving_cinnabars_gym_after_blaine_declines_bills_one_island_offer(live):
    """A chain run hit Bill's scene right after the Volcano Badge, A-mashed 'Come with me to One Island?' (the cursor starts on YES) and sailed to the Sevii Islands, where the router has no ferry
    and heal() found no way home. The Elite Four does not need that trip: answer NO and the Cinnabar Pokémon Center is the destination."""
    live.load("blaine_won")
    assert tuple(live.r.read_current_map()) == (12, 0) and live.r.read_var(0x4071) == 1
    out = live.c._go_to("Pokemon Center", mode="flee")
    here = tuple(live.r.read_current_map())
    assert here[0] != 32 and here != (3, 12), f"sailed to One Island: {here} / {out}"
    assert out.startswith("Arrived") and here == (12, 5), (here, out)
    assert live.r.read_var(0x4071) == 2                      # Bill 'will wait in the Pokémon Center'


def test_flee_battle_escapes_when_the_move_menu_is_the_screen(live):
    """The 2026-11-21 chain sat 2,466 calls on 'There's no PP left for this move!': flee_battle pressed A in the FIGHT menu (re-picking the zero-PP Surf) instead of backing out to RUN.
    The fixture is that exact wild Spearow battle (Lapras, every attacking move at 0 PP)."""
    live.load("zeropp_move_menu")
    assert live.r.detect_context() == GameContext.IN_BATTLE
    out = live.c._execute("flee_battle", "{}")
    assert "Got away" in out and live.r.detect_context() != GameContext.IN_BATTLE, out


def test_heal_from_route_23_with_a_fainted_party_goes_round_to_viridian(live):
    """Chain run 14 looped 700 calls on Route 23 / Victory Road with five fainted Pokémon: heal() aimed at the Indigo Plateau's Center (the graph's nearest, via the North edge) and, when
    that was not walkable, gave up. It must try the next Center — Viridian's, across Route 23's Surf gap."""
    live.load("zeropp_move_menu")
    live.c._execute("flee_battle", "{}")
    assert tuple(live.r.read_current_map()) == (3, 42)
    out = live.c._execute("heal", "{}")
    assert out.startswith("Healed the party"), out
    assert tuple(live.r.read_current_map()) == (5, 4)               # Viridian's Pokémon Center


def test_go_to_from_the_middle_of_route_23s_lake_routes_by_the_shores(live):
    """The player was surfing mid-lake at Route 23 (9,97) after a trip was interrupted: the plain-map start used the phantom South connection and every go_to / heal / quest said
    'No walkable opening on the South edge' (chain run 15, 5,400 calls). It must route round by the south gatehouse."""
    live.load("route23_stuck")
    assert tuple(live.r.read_current_map()) == (3, 42) and live.c._surfing()
    out = live.c._execute("go_to", json.dumps({"destination": "Route 22"}))
    assert out.startswith("Arrived at Route 22"), out
    assert tuple(live.r.read_current_map()) == (3, 41)


def test_run_episode_ends_with_reason_stalled_when_the_observer_says_so(live):
    """run_episode(should_stop=…): a chain policy that has recorded a stall ends the run instead of repeating it to the step cap."""
    import main
    live.load("route23_stuck")
    res = main.run_episode(live.rt, goal=None, max_steps=50, max_wall_s=120, verbose=False, should_stop=lambda: "test: no progress")
    assert res.reason == "stalled" and not res.passed and res.steps == 0, res


def test_elite_four_flies_to_the_plateau_instead_of_walking_victory_road_again(live):
    """After a blackout the walk to the League is Victory Road again, whose boulder puzzles reset on leaving the floor and which quest('elite_four') cannot solve: a chain run looped 300 calls
    between Route 23 and the cave. With the Plateau visited and a Fly user, the driver flies to the League's door."""
    from agent.skills.league import ROOM_BY_MAP
    live.load("route23_stuck")
    assert live.r.read_flag(0x899) and tuple(live.r.read_current_map()) == (3, 42)
    out = live.c._get_elite_four(auto_trainers=True)
    assert tuple(live.r.read_current_map()) in {(3, 9), (13, 0), *ROOM_BY_MAP}, (live.r.read_current_map(), out)


def test_heal_from_pallet_town_goes_to_moms_house_not_a_center(live):
    """From Route 21 the nearest Pokémon Center is Cinnabar's (a grinder walked it dozens of times); Mom heals for free at home in Pallet, a few tiles away."""
    live.load("route23_stuck")
    assert "Flew" in live.c._fly_to("Pallet"), live.r.read_current_map()
    live.heal_hp()
    party = live.r.read_party()
    live.m.write16(Addr.PARTY_DATA + 0x56, 1)                        # the lead is nearly dead
    assert live.c._party_needs_heal()
    out = live.c._execute("heal", "{}")
    assert tuple(live.r.read_current_map()) == (4, 0), (live.r.read_current_map(), out)
    assert "Mom" in out and not live.c._party_needs_heal(), out
    assert len(party) == len(live.r.read_party())


def test_the_heal_destination_from_route_21_is_pallet_not_cinnabar(live):
    live.load("route23_stuck")
    live.c._fly_to("Pallet")
    out = live.c._execute("go_to", json.dumps({"destination": "Route 21"}))
    assert tuple(live.r.read_current_map()) in {(3, 37), (3, 39)} or "appeared" in out, out
    dest, _ = live.c._resolve_destination("Pokemon Center")
    assert dest == (4, 0), dest


def test_grind_works_inside_the_pokemon_mansion(live):
    """The Mansion has no tall grass — every floor tile rolls an encounter — so grind() said 'no grass here' and walked out to a route. Its grass step must now pace the floor until a wild Pokémon appears."""
    from knowledge.map_graph import CAVE_GRIND_MAPS
    live.load("mansion1f_stairs")
    here = tuple(live.r.read_current_map())
    assert here in CAVE_GRIND_MAPS, here
    live.heal_hp()
    assert live.c._nearest_grass() is not None
    assert live.r.read_player_pos() not in live.c._grind_tiles()          # the arrival tile is the staircase: not somewhere to pace
    floor, st = tuple(live.r.read_current_map()), {"stuck": 0, "reloc": 0}
    for _ in range(300):
        if live.r.detect_context() == GameContext.IN_BATTLE:
            break
        assert live.c._grass_step(st, "grind()") is None, st
        assert tuple(live.r.read_current_map()) == floor or live.r.detect_context() == GameContext.IN_BATTLE, "pacing stepped onto a staircase"   # a watched run ping-ponged between floors
    assert live.r.detect_context() == GameContext.IN_BATTLE, live.r.read_player_pos()
    foe = live.r.read_enemy_lead()
    assert tuple(live.r.read_current_map()) in CAVE_GRIND_MAPS and foe and 20 <= foe.level <= 40, (foe, live.r.read_current_map())


def _make_foe_shiny(live):
    """Re-key gEnemyParty[0] with an OT id that makes its PID shiny (the substructures are XORed with PID ^ OT id, so they must be re-encrypted)."""
    b = Addr.ENEMY_PARTY
    raw = bytearray(live.m.read8(b + i) for i in range(100))
    pid, old_ot = int.from_bytes(raw[0:4], "little"), int.from_bytes(raw[4:8], "little")
    new_ot = (pid >> 16) ^ (pid & 0xFFFF)                       # shiny value 0
    for i in range(32, 80, 4):
        word = int.from_bytes(raw[i:i + 4], "little") ^ pid ^ old_ot ^ pid ^ new_ot
        raw[i:i + 4] = word.to_bytes(4, "little")
    raw[4:8] = new_ot.to_bytes(4, "little")
    for i in range(100):
        live.m.write8(b + i, raw[i])


def test_a_shiny_wild_pokemon_is_not_fled_from_or_auto_fought(live):
    """A watched run ice-beamed a shiny Tangela: a shiny must be caught, so no flee, no autopilot, and the observation says so."""
    live.load("mansion1f_stairs")
    live.heal_hp()
    st = {"stuck": 0, "reloc": 0}
    for _ in range(300):
        if live.r.detect_context() == GameContext.IN_BATTLE:
            break
        live.c._grass_step(st, "grind()")
    assert live.r.detect_context() == GameContext.IN_BATTLE
    live.c._wait_idle()                                        # past the intro: the foe's HP is only populated once the battle settles
    live.m.tick(120)
    assert live.r.read_wild_shiny() is None                    # an ordinary foe
    species = live.r.read_enemy_lead().species_id
    _make_foe_shiny(live)
    foe = live.r.read_wild_shiny()
    dbg = live.r.read_enemy_lead()
    assert foe is not None and foe.species_id == species and foe.is_shiny, (foe, dbg, hex(dbg.personality), hex(dbg.ot_id), species, live.r.detect_context())
    assert live.c._flee_battle().startswith("Not fleeing")
    live.c._auto_fight()
    assert live.r.detect_context() == GameContext.IN_BATTLE and live.r.read_wild_shiny().current_hp == foe.current_hp     # not one hit was thrown
    assert "SHINY" in live.c._yield_encounter("Route 1", False, None, None)


def test_a_trip_between_mansion_floors_never_doubles_back_down_to_1f(live):
    """A watched run: after every wild battle on 2F the trip to B1F walked back DOWN to 1F (go_to's warp graph: fewest hops), the Mansion planner led it up again, and the
    trip ping-ponged. Inside the Mansion go_to now follows the planner floor to floor: from 2F it climbs to 3F and drops through the hole — 1F is only touched at the end."""
    live.load("mansion1f_stairs")
    live.heal_hp()
    c = live.c
    c._go_to("Cinnabar Island", mode="flee")
    assert c._go_to("Pokemon Mansion 2F", mode="flee").startswith("Arrived")
    floors = []
    for name in ("_walk_to", "_take_warp", "_walk_far"):
        orig = getattr(c, name)

        def spy(*a, _o=orig, **k):
            r = _o(*a, **k)
            floors.append(tuple(live.r.read_current_map()))
            return r
        setattr(c, name, spy)
    assert c._go_to("Pokemon Mansion B1F", mode="flee").startswith("Arrived")
    assert tuple(live.r.read_current_map()) == (1, 62)
    assert (1, 61) in floors and (1, 59) not in floors[:floors.index((1, 61))], floors      # up to 3F first; never back down to 1F on the way


def test_victory_road_pushing_a_boulder_up_from_the_entrance_tile_does_not_leave_the_cave(live):
    """A watched run: 1F's switch boulder ends up at (11,19), directly above the cave's entrance arrow warp (11,20), and the push UP has to be made FROM that tile. The push's 'Use Strength?' answer probed the
    choice box with a Down press — which fires the entrance's down-arrow warp, walked out, reset the boulders, and the whole 19-push sequence started over. Pushing from the entrance tile must keep the player in the cave."""
    import pytest
    live.load("celadon_gym_door")
    if live.r.read_current_map() != (10, 16):
        pytest.skip("fixture is not at the Celadon gym door")
    c = live.c
    c._execute("go_to", json.dumps({"destination": "Celadon City"}))
    live.fly_to("viridian city", badges=0xFF)
    live.strong_lead()
    pushes = []
    orig = c._vr_push

    def push(stand, direction):
        orig(stand, direction)
        pushes.append((tuple(stand), direction, tuple(live.r.read_current_map())))
    c._vr_push = push
    for _ in range(60):
        if live.r.detect_context().name != "IN_BATTLE":
            live.boost_party()
            live.patch_mon(0, moves=[75, 57, 70, 19], pps=[25, 15, 15, 15])
        else:
            c._auto_fight()
            continue
        c._execute("quest", json.dumps({"name": "victory_road", "auto_trainers": True}))
        if any(p[0] == (11, 20) for p in pushes):
            break
    entrance = [p for p in pushes if p[0] == (11, 20)]
    assert entrance, pushes
    assert all(p[2] == (1, 39) for p in entrance), entrance                          # still on 1F after pushing from the entrance tile


def test_go_to_the_plateau_from_inside_victory_road_runs_the_boulder_quest(live):
    """Two watched runs stood on Victory Road 2F calling go_to('Indigo Plateau') / walk_to ('No walkable path ... to (36,17)') for hundreds of calls: the warp graph cannot push the
    boulder onto the second floor switch that opens the barrier before the south-east ladder. From inside the cave go_to now hands over to quest('victory_road'), which solves it
    from wherever the player stands (the 2F checkpoint of the stuck run: the 3F boulder already dropped, the west switch pressed)."""
    live.load("vr_2f_stuck")
    c = live.c
    live.strong_lead()
    out = ""
    for _ in range(80):                                                              # every wild battle comes back to the caller, auto_trainers or not
        if live.r.detect_context().name == "IN_BATTLE":
            c._auto_fight()
            continue
        live.boost_party()
        live.patch_mon(0, moves=[75, 57, 70, 19], pps=[25, 15, 15, 15])
        out = c._execute("go_to", json.dumps({"destination": "Indigo Plateau", "force": True, "auto_trainers": True}))
        if live.r.read_flag(0x899):
            break
    assert live.r.read_flag(0x899), out


def test_walking_back_south_through_victory_road_after_the_plateau_without_fly(live):
    """A watched run reached the Plateau without Fly, then grind() had to walk back: leaving the cave north RESETS its switches, so the way down is the puzzle in reverse (3F's push,
    2F west's push, 1F's two pushes) — go_to looped on 'No walkable path from (36,17) to (48,12)' at a walled-in ladder tile. From the Plateau, go_to Route 22 now walks the reverse route."""
    live.load("vr_2f_stuck")
    c = live.c
    live.strong_lead()
    for _ in range(80):                                                              # first up to the Plateau (the quest from the stuck checkpoint); every wild battle comes back here
        if live.r.detect_context().name == "IN_BATTLE":
            c._auto_fight()
            continue
        live.boost_party()
        live.patch_mon(0, moves=[75, 57, 70, 19], pps=[25, 15, 15, 15])
        c._execute("go_to", json.dumps({"destination": "Indigo Plateau", "force": True, "auto_trainers": True}))
        if live.r.read_flag(0x899):
            break
    assert live.r.read_flag(0x899)
    out = ""
    for _ in range(80):
        if live.r.detect_context().name == "IN_BATTLE":
            c._auto_fight()
            continue
        live.boost_party()
        live.patch_mon(0, moves=[75, 57, 70, 19], pps=[25, 15, 15, 15])
        out = c._execute("go_to", json.dumps({"destination": "Route 22", "force": True, "auto_trainers": True}))
        if tuple(live.r.read_current_map()) == (3, 41):
            break
    assert tuple(live.r.read_current_map()) == (3, 41), (out, tuple(live.r.read_current_map()), live.r.read_player_pos())


def test_heal_on_victory_road_3f_with_an_empty_bag_goes_on_to_the_plateau_center(live, monkeypatch):
    """Watched runs: with nothing in the Bag, heal() from the cave's far side walked the reverse puzzle out, flew to Viridian and then walked all the way back. Past the middle (3F, 2F's east
    half) the Plateau's Center is the nearer one — and the way on: heal() / go_to('Pokemon Center') now run the cave's own planner forward and heal there."""
    live.load("vr_2f_stuck")
    c = live.c
    live.strong_lead()
    live.warp_to((1, 41), 16, 6)
    monkeypatch.setattr(c, "_field_heal", lambda *a, **k: [])
    assert c._plateau_center_nearer()
    out = ""
    for _ in range(60):
        if live.r.detect_context().name == "IN_BATTLE":
            c._auto_fight()
            continue
        live.boost_party()
        live.patch_mon(0, moves=[75, 57, 70, 19], pps=[25, 15, 15, 15])            # Surf & co: an Electric lead cannot scratch the cave's Ground trainers
        live.m.unrestricted_writes = True
        live.m.write16(Addr.PARTY_DATA + 0x56, max(1, live.r.read_party()[0].max_hp // 3))        # hurt, so heal() has something to do
        out = c._execute("heal", "{}")
        if out.startswith("Healed"):
            break
    assert out.startswith("Healed the party") and live.r.read_current_map()[0] == 13, (out, live.r.read_current_map())


def test_fly_inside_a_cave_is_refused_at_once_and_opens_no_menu(live):
    """Watched runs: fly_to / grind's fly-out from inside Victory Road opened the Pokémon menu, waited ten seconds for a map that never came, and left the menus for the next tool to trip over."""
    live.load("vr_2f_stuck")
    live.strong_lead()
    out = live.c._execute("fly_to", json.dumps({"town": "Viridian"}))
    assert "Fly only works outdoors" in out and "Victory Road" in out, out
    assert live.r.detect_context().name == "OVERWORLD"


def test_go_to_victory_road_1f_from_the_plateau_side_flies_south_not_to_the_plateau(live):
    """A watched run on the Plateau side asked for 'Victory Road' (its 1F, the cave's SOUTH door): the flight picked the Indigo Plateau ("saves 328 tiles" — the cave backwards, through the
    warp graph) and the walk then died on Route 23's north half with 'No walkable path from (11,0) to (5,28)'. The Plateau is no landing for a trip to a place south of the cave: it flies
    to a town south of it and walks to the 1F door from there."""
    live.load("route23_stuck")
    c = live.c
    live.set_badges(0xFF)
    live.set_flag(0x899)
    live.patch_mon(0, moves=[75, 57, 70, 19], pps=[25, 15, 15, 15])               # Strength on the lead; the fixture's Pidgeot knows Fly
    live.warp_to((3, 42), 11, 0)                                                  # Route 23's north half, as after the Plateau
    first = c._execute("go_to", json.dumps({"destination": "Victory Road 1F", "force": True}))
    assert "Flew to Indigo Plateau" not in first and "No walkable path" not in first, first
    for _ in range(12):
        if live.r.detect_context().name == "IN_BATTLE":
            c._auto_fight()
            continue
        if tuple(live.r.read_current_map()) == (1, 39):
            break
        live.boost_party()
        c._execute("go_to", json.dumps({"destination": "Victory Road 1F", "force": True, "auto_trainers": True}))
    assert tuple(live.r.read_current_map()) == (1, 39), (tuple(live.r.read_current_map()), live.r.read_player_pos())


def test_victory_road_is_gated_on_fly(live):
    """Victory Road has no grass beyond it and no quick way home without Fly: quest('victory_road') and go_to Victory Road both refuse until someone knows Fly (they refuse before walking anywhere)."""
    live.load("route23_stuck")
    c = live.c
    live.set_badges(0xFF)
    live.set_flag(0x899, False)                                                  # the Plateau has not been visited
    live.patch_mon(0, moves=[75, 57, 70, 22], pps=[25, 15, 15, 25])             # Strength ...
    live.patch_mon(2, moves=[17, 16, 98, 33], pps=[35, 35, 30, 35])             # ... and the fixture's Pidgeot (it knows Fly) loses it: Wing Attack, Gust, Quick Attack, Tackle
    here = tuple(live.r.read_current_map())
    out = c._execute("quest", json.dumps({"name": "victory_road"}))
    assert out.startswith("Not yet — Fly first"), out
    out = c._execute("go_to", json.dumps({"destination": "Victory Road 1F", "force": True}))
    assert "Fly" in out and "quest('fly')" in out, out
    assert tuple(live.r.read_current_map()) == here


def test_grind_works_inside_victory_road_and_a_heal_walks_out_to_viridian(live):
    """Victory Road's wild L32-48 are the nearest decent training for a team past the gyms (a watched run walked to Cinnabar's Mansion instead): grind paces 1F's floor like the Mansion's, never
    stepping onto the entrance arrow warp, and a heal in the middle of a session walks OUT (the reverse puzzle, 1F is the entrance hall) to Viridian's Center instead of draining the Bag."""
    import pytest
    live.load("celadon_gym_door")
    if live.r.read_current_map() != (10, 16):
        pytest.skip("fixture is not at the Celadon gym door")
    c = live.c
    c._execute("go_to", json.dumps({"destination": "Celadon City"}))
    live.fly_to("viridian city", badges=0xFF)
    live.strong_lead()
    live.patch_mon(0, moves=[75, 57, 70, 19], pps=[25, 15, 15, 15])               # Razor Leaf, Surf, Strength, Fly
    for _ in range(40):
        if live.r.detect_context().name == "IN_BATTLE":
            c._auto_fight()
            continue
        c._execute("go_to", json.dumps({"destination": "Victory Road 1F", "force": True, "auto_trainers": True}))
        if tuple(live.r.read_current_map()) == (1, 39):
            break
    assert tuple(live.r.read_current_map()) == (1, 39)
    assert live.r.read_player_pos() not in c._grind_tiles()                          # the arrival tile is the entrance arrow warp
    st = {"stuck": 0, "reloc": 0}
    for _ in range(300):
        if live.r.detect_context().name == "IN_BATTLE":
            break
        assert c._grass_step(st, "grind()") is None, st
        assert tuple(live.r.read_current_map()) == (1, 39) or live.r.detect_context().name == "IN_BATTLE", "pacing walked out of the cave"
    assert live.r.detect_context().name == "IN_BATTLE"
    foe = live.r.read_enemy_lead()
    assert foe and 30 <= foe.level <= 50, foe
    for _ in range(60):
        if live.r.detect_context().name != "IN_BATTLE":
            break
        c._auto_fight()
    live.patch_mon(1, pps=[0, 0, 0, 0])                                              # a team that needs a Center
    out = ""
    for _ in range(25):
        if live.r.detect_context().name == "IN_BATTLE":
            c._auto_fight()
            continue
        out = c._execute("heal", "{}")
        if out.startswith("Healed the party"):
            break
    assert out.startswith("Healed the party"), out
    assert tuple(live.r.read_current_map()) == (5, 4), tuple(live.r.read_current_map())           # Viridian's Pokémon Center


def test_inside_an_elite_four_room_heal_uses_the_bag_and_nothing_leaves_the_room(live):
    """A watched run beat Lorelei, then called heal() / shop() / go_to('Pokemon Center') / walk_to from the sealed room for ~300 calls ('No walkable path ... (6,12)'). The room is sealed: heal() must
    heal from the Bag (Revive, the smallest fitting Potion) and say so; go_to anywhere else explains the seal; the observation says so too."""
    live.load("league_door")                                        # in the Plateau's Center: the north door leads into Lorelei's room (and seals)
    c = live.c
    c._walk_to(4, 1)
    c._advance_to_control(tries=40)
    live.m.tick(120)
    here = tuple(live.r.read_current_map())
    from knowledge.league_rooms import LEAGUE_ROOM_MAPS
    assert here in LEAGUE_ROOM_MAPS and live.r.detect_context().name == "OVERWORLD", (here, live.r.detect_context())
    party = live.r.read_party()
    for slot in (0, 1):                                             # one fainted, one at a sliver of HP
        live.m.write16(Addr.PARTY_DATA + 100 * slot + 0x56, 0 if slot == 0 else 5)
    live.give_item(24, 2)                                           # Revive
    live.give_item(21, 3)                                           # Hyper Potion
    assert len(party) >= 2
    out = c._execute("heal", "{}")
    assert "sealed" in out and "Healed from the Bag" in out, out
    assert tuple(live.r.read_current_map()) == here
    p = live.r.read_party()
    assert p[0].current_hp > 0 and p[1].current_hp >= 0.6 * p[1].max_hp, [(m.current_hp, m.max_hp) for m in p[:2]]
    live.m.write32(Addr.PARTY_DATA + 100 * 1 + 0x50, 0x40)         # the second Pokémon is paralysed (the fixture Bag holds Paralyze Heals)
    out = c._execute("heal", "{}")
    assert "Paralyze Heal on" in out, out                           # the cheap specific cure, not a Full Heal
    assert live.m.read32(Addr.PARTY_DATA + 100 * 1 + 0x50) == 0
    out = c._execute("go_to", json.dumps({"destination": "Pokemon Center"}))
    assert "SEALED IN" in out and tuple(live.r.read_current_map()) == here, out
    from agent.observation import build_observation  # noqa: F401  (the section is exercised by the unit tests)


def test_the_elite_four_level_wall_refuses_every_call(live):
    """A run threw itself at the League eleven times with a team under its recommended levels: the first call warned, every later one went ahead. The level shortfall is a wall now."""
    live.load("league_door")
    c = live.c
    for slot in range(len(live.r.read_party())):
        live.patch_mon(slot, level=40, exp=64000)
    for _ in range(3):
        out = c._execute("quest", json.dumps({"name": "elite_four"}))
        assert out.startswith("Not ready for quest('elite_four')") and "cannot be skipped" in out, out
        assert tuple(live.r.read_current_map()) == (13, 0)               # it never walked to the door


def test_the_optional_loss_rule_raises_the_bar_once_per_loss_and_then_lets_the_model_decide(live):
    """LEAGUE_LOSS_RULE=advise (default): after two losses the League's recommended levels rise by 2 each (L58 / L50+). A team that meets the BASE levels but not the raised ones is told so
    once — training is encouraged, not forced — and the next quest call goes ahead (the model keeps its autonomy)."""
    from knowledge.growth import exp_for_level
    from knowledge.growth_data import GROWTH_RATE
    live.load("league_door")
    c = live.c
    live.league_ready(49)                                            # five at L49 (base: L46+), ...
    mon = live.r.read_party()[0]
    live.patch_mon(0, level=55, exp=exp_for_level(GROWTH_RATE.get(mon.species_id, 0), 55))      # ... and a L55 ace (base: L54): the base levels are met, two losses' worth (L58 / L50+) are not
    c.ltm.data["league_losses"] = 2
    live.give_item(21, 12)                                           # Potions and Revives enough that the (separate, one-time) supplies warning stays quiet
    live.give_item(24, 4)
    out = c._execute("quest", json.dumps({"name": "elite_four"}))
    assert "lost in the Pokémon League 2 losses" in out and "encouraged, not required" in out, out
    assert tuple(live.r.read_current_map()) == (13, 0)
    out = c._execute("quest", json.dumps({"name": "elite_four"}))
    assert "lost in the Pokémon League" not in out and not out.startswith("Not ready"), out          # the second call goes ahead
    assert tuple(live.r.read_current_map()) != (13, 0) or live.r.detect_context().name == "IN_BATTLE"


def test_a_connection_the_map_calls_unreachable_is_dead_at_once_not_retried_for_thirty_calls(live, monkeypatch):
    """Route 23 (latest watched runs): from the lake's shores go_to planned a phantom 'North' connection (that half of the map is only reachable through the cave), go_to_map answered
    "Couldn't get to the North edge … no walkable path to any of its tiles", the player had moved a little on the way, and that counted as progress — the dead edge was retried for 10-30
    calls per trip. Now the edge is marked dead on that answer, the router plans around it, and when nothing is left go_to says so."""
    import knowledge.map_graph as mg
    live.load("zeropp_move_menu")
    c = live.c
    live.c._execute("flee_battle", "{}")
    calls = []

    def fake_route(start, goal, warps=True, avoid_edges=(), avoid_maps=(), coarse=True):
        return None if avoid_edges else [("connection", "North", (3, 9))]
    monkeypatch.setattr(mg, "route_to", fake_route)
    monkeypatch.setattr(c, "_fly_towns", lambda: {})                  # this test is about the walking planner: a Fly user would simply fly to the Plateau

    def fake_go_to_map(direction, dest=None):
        calls.append(direction)
        c.mgba.tap("Up")                                          # the walk toward the edge moved the player a little: formerly "progress"
        c.mgba.tick(20)
        return "Couldn't get to the North edge from (10, 71): no walkable path to any of its tiles (something splits this map — water, a wall, a boulder)."
    monkeypatch.setattr(c, "_go_to_map", fake_go_to_map)
    out = c._go_to("Indigo Plateau", mode="flee")
    assert len(calls) <= 2, calls
    assert "Every way to Indigo Plateau" in out and "blocked" in out, out


def test_victory_road_upper_floors_do_not_gate_go_to_on_a_heal_that_cannot_happen(live):
    """24 go_to calls in the latest runs were refused with 'heal() at a Pokémon Center' while the player stood on Victory Road 2F / 3F, where heal() can only use the Bag (the model's way out was
    force=true). The hurt party stays a warning there; on an ordinary route the gate still holds."""
    from game.constants import Addr
    live.load("vr_2f_stuck")
    c = live.c
    for slot in range(len(live.r.read_party())):
        live.m.write16(Addr.PARTY_DATA + 100 * slot + 0x56, 1)                      # everybody at 1 HP
    c._go_to = lambda *a, **k: "TRIP"
    out = c._execute("go_to", json.dumps({"destination": "Indigo Plateau"}))
    assert out.startswith("TRIP"), out
    live.load("zeropp_move_menu")                                                    # Route 23, an ordinary road
    c._execute("flee_battle", "{}")
    c._go_to = lambda *a, **k: "TRIP"
    for slot in range(len(live.r.read_party())):
        live.m.write16(Addr.PARTY_DATA + 100 * slot + 0x56, 1)
    out = c._execute("go_to", json.dumps({"destination": "Route 22"}))
    assert out.startswith("Not travelling yet"), out


def test_quest_victory_road_is_not_done_from_inside_the_cave_but_is_on_the_plateau_side(live):
    """The quest reads 'already done' once the Plateau was visited — a dead end for a player back inside the cave or south of it (the boulders reset when you leave)."""
    live.load("vr_2f_stuck")
    c = live.c
    live.set_flag(0x899, True)
    live.give_item(21, 12)                                                           # supplies enough that the (separate, one-time) supplies warning stays quiet
    live.give_item(24, 4)
    assert not c._plateau_side()
    c._get_victory_road = lambda auto_trainers=False: "DRIVER"
    assert c._execute("quest", json.dumps({"name": "victory_road"})) == "DRIVER"
    live.load("league_door")                                                         # the Plateau's Center: done
    live.set_flag(0x899, True)
    assert c._plateau_side()
    assert c._execute("quest", json.dumps({"name": "victory_road"})).endswith("already done.")


def test_walk_to_inside_the_cave_blames_the_barrier_not_surf(live):
    """'Couldn't start Surf — no reachable shore' came back 27 times for Victory Road targets cut off by boulders / barriers: there is no water in the cave, so the diagnosis sent the model after the
    wrong thing. It now says what is in the way and which tool plans it."""
    live.load("vr_2f_stuck")
    c = live.c
    out = c._walk_to(36, 17)                                                         # the south-east ladder, behind the second switch's barrier
    assert "Surf" not in out, out
    assert out.startswith("No walkable path") and "quest('victory_road')" in out, out


def test_ether_and_elixir_restore_pp_in_the_field_and_the_move_is_chosen(live):
    """A watched run held an Ether and an Elixir all game and its Lapras fought a room at 'Thunder has no PP left'. Field use: an Ether asks 'Restore which move?' (a list over the party menu) —
    the driver reads that list's cursor to the wanted move (or the most depleted one); an Elixir refills every move; _field_pp spends them where PP ran out."""
    live.load("league_door")
    c = live.c
    live.give_item(34, 3)                                            # Ether
    live.give_item(36, 1)                                            # Elixir
    for move, pps, want in (("Ice Beam", [1, 1, 0, 1], [1, 1, 10, 1]), ("Surf", [5, 10, 0, 3], [5, 10, 0, 13]), ("", [5, 10, 4, 15], [5, 10, 10, 15])):
        live.patch_mon(0, pps=pps)                                   # Venusaur: Hyper Beam, Earthquake, Ice Beam, Surf
        out = c._field_use_item("Ether", target="1", move=move)
        assert out.startswith("Used Ether"), out
        assert live.r.read_party()[0].pp == want, (move, live.r.read_party()[0].pp)
    live.patch_mon(0, pps=[1, 1, 1, 1])
    assert c._field_pp() == ["Elixir on Venusaur"]                   # a total gap of 15+ PP: the Elixir
    assert live.r.read_party()[0].pp == [5, 10, 10, 11]


def test_ether_in_battle_restores_the_chosen_move_and_costs_the_turn(live):
    """The same in battle (the battle Bag → party menu → the move list): use_item('Ether', move=…) refills that move; an Elixir every move; full PP is refused without spending a turn."""
    live.load("league_agatha")                                       # Agatha's room, mid-battle
    c = live.c
    live.give_item(34, 3)
    live.give_item(36, 1)
    active = live.r.read_active_battle_species()
    slot = next(i for i, p in enumerate(live.r.read_party()) if p.species_id == active)      # Pidgeotto: Tackle, Sand Attack, Gust, Quick Attack
    for move, idx in (("Quick Attack", 3), ("Sand Attack", 1)):
        pps = [1, 1, 1, 1]
        live.patch_mon(slot, pps=pps)
        out = c._use_item("Ether", move)
        assert out.startswith("Used Ether") and "cost your turn" in out, out
        got = live.r.read_party()[slot].pp
        assert got[idx] == 11 and sum(got) == 14, (move, got)       # only that move gained 10
    assert live.r.detect_context().name == "IN_BATTLE"


def _stage_fly(live):
    """The lead knows Fly, all eight badges, every town visited, trainers beaten (navigation tests: a fight on the way is noise)."""
    from agent.skills.hm import FLY_SPOTS
    live.patch_mon(0, moves=[33, 19, 0, 0], pps=[35, 15, 0, 0])
    live.set_badges(0b11111111)
    for spot in FLY_SPOTS.values():
        live.set_flag(spot[2])
    live.defeat_all_trainers()


def test_go_to_flies_when_the_walk_is_long_from_the_street_and_from_inside_a_center(live):
    """A watched run with Fly on the team walked Plateau → Route 15 through Victory Road, Viridian Forest and Mt. Moon, and to Saffron and back the same way, never calling fly_to.
    go_to now flies to the visited town nearest the destination when that saves enough walking — and walks out of a Pokémon Center's door first."""
    live.load("vermilion")
    _stage_fly(live)
    c = live.c
    out = c._execute("go_to", json.dumps({"destination": "Pewter City", "force": True}))
    assert tuple(live.r.read_current_map()) == (3, 2) and "Flew to Pewter City" in out, out
    live.load("vermilion")
    _stage_fly(live)
    c._go_to("Pokemon Center", mode="flee")
    assert tuple(live.r.read_current_map())[0] != 3                  # inside the Center
    out = c._execute("go_to", json.dumps({"destination": "Pewter City", "force": True}))
    assert tuple(live.r.read_current_map()) == (3, 2) and "Flew to Pewter City" in out, out


def test_a_wedged_victory_road_floor_is_reset_by_leaving_and_coming_back(live, monkeypatch):
    """A watched run looped on 'No route through Victory Road 1F' (boulders where the puzzle cannot use them) for 200 calls. The cave reloads its boulders every time a floor loads, so
    the planner now leaves by the entrance arrow and walks back in. `vr1f_wedged` = the run's checkpoint on 1F, a boulder pushed to (4,11). The wedge is simulated: no route until the reset."""
    from knowledge import vr_route
    live.load("vr1f_wedged")
    c = live.c
    live.strong_lead()
    monkeypatch.setattr(c, "_escape_ahead", lambda *_a: "")            # this run has the Plateau visited and a Dugtrio that knows Dig: left alone it digs out and flies, past the puzzle under test
    monkeypatch.setattr(c, "_fly_ahead", lambda *_a: "")
    warps = []
    orig = c._vr_warp
    monkeypatch.setattr(c, "_vr_warp", lambda pos, tile, button, here: (warps.append(tuple(tile)), orig(pos, tile, button, here))[1])
    orig_plan = vr_route.plan
    monkeypatch.setattr(vr_route, "plan", lambda here, pos, boulders, *a, **k:
                        None if (11, 20) not in warps and set(map(tuple, boulders)) != set(vr_route.initial_boulders(here)) else orig_plan(here, pos, boulders, *a, **k))
    for _ in range(120):                                             # every wild battle comes back to the caller
        if live.r.detect_context().name == "IN_BATTLE":
            c._auto_fight()
            continue
        live.boost_party()
        c._execute("go_to", json.dumps({"destination": "Indigo Plateau", "force": True, "auto_trainers": True}))
        if (11, 20) in warps and tuple(live.r.read_current_map()) == (3, 9):
            break                                                     # the flag is already set here, so it cannot say we arrived
    assert tuple(live.r.read_current_map()) == (3, 9), (warps, tuple(live.r.read_current_map()))
    assert (11, 20) in warps, warps                                  # out by the entrance arrow and back in


def test_a_potion_for_a_fainted_pokemon_is_refused_with_the_revive_rule(live):
    """The model asked for a Potion on a fainted team mate and got 'no effect' after driving the whole Bag menu. Now the refusal says a Revive (or heal()) is what a fainted Pokémon needs."""
    live.load("threemon")
    c = live.c
    live.give_item(13, 2)
    live.give_item(24, 1)
    live.m.write16(Addr.PARTY_DATA + 100 * 1 + 0x56, 0)                    # slot 2 faints
    out = c._field_use_item("Potion", target="2")
    assert "fainted" in out and "Revive" in out, out
    out = c._field_use_item("Revive", target="1")
    assert "has not fainted" in out, out
    assert "fainted" in c._field_use_item("Potion"), "no target: nobody hurt but one fainted → say why"


def test_shop_before_the_league_flies_to_a_mart_that_sells_hyper_potions(live):
    """A watched League run (27 losses) restocked at the Plateau's clerk — Max Potions ¥2500, Full Restores ¥3000, no Hyper Potions — and bought its Revives last. With eight badges and the
    money, shop() now goes where Hyper Potions (¥1200 for 200 HP) are sold (by Fly: Cinnabar, which sells Ultra Balls too), and buys Revives first. shop(item=…) still buys from the nearest mart."""
    live.load("league_door")
    _stage_fly(live)
    c = live.c
    c.ltm.data["badges_earned"] = 8
    live.set_money(12000)
    before = dict(live.r.read_bag())
    out = c._execute("shop", "{}")
    assert tuple(live.r.read_current_map()) == (12, 7), out                  # inside Cinnabar's Mart
    bag = dict(live.r.read_bag())
    assert bag.get(21, 0) > before.get(21, 0) and bag.get(24, 0) > before.get(24, 0), (out, bag)         # Hyper Potions and Revives
    assert bag.get(20, 0) == before.get(20, 0) and bag.get(19, 0) == before.get(19, 0), out               # no Max Potions / Full Restores


def test_load_state_does_not_rewind_a_loaded_battery_save(live, tmp_path):
    """#380: with a battery save loaded, a state from a LATER point (7 badges) rewinds RAM only — after a power cycle 'Continue' still loads the .sav's own save."""
    import shutil

    import main
    from live.conftest import LIVE_DIR
    shutil.copyfile(LIVE_DIR / "work.sav", tmp_path / "work.sav")      # a COPY: the cartridge save is file-backed, and a later in-game save would overwrite the fixture
    assert live.m.load_save(str(tmp_path / "work.sav"))
    main.drive_into_gameplay(live.m, live.r)
    before = (live.r.read_badges()[0], live.r.read_current_map())
    live.load("blaine_won")
    assert live.r.read_badges()[0] == 7                              # RAM really is the later state
    main.drive_into_gameplay(live.m, live.r)
    assert (live.r.read_badges()[0], live.r.read_current_map()) == before


def test_the_side_quest_log_opens_at_the_right_point_and_closes_when_done(live):
    """#356 from a real early fixture (Misty beaten): the Old Rod is on offer; collecting it (flag 0x240) moves it to 'done' and out of the digest."""
    from agent.story import side_ctx
    from knowledge import story_beats as sb
    live.load("post_misty")
    listing = live.c._quest_tool("")
    assert "SIDE QUESTS — available now" in listing and "▶ old_rod:" in listing and "▶ dig:" in listing
    status = live.c._story()
    line = sb.digest(status, side_ctx(live.r))
    assert line.startswith("SIDE QUESTS you can do now") and "old_rod" in line
    live.set_flag(0x240)                                                                  # FLAG_GOT_OLD_ROD
    done_line = next(ln for ln in live.c._quest_tool("").splitlines() if ln.startswith("SIDE QUESTS — done:"))
    assert "old_rod" in done_line
    assert "old_rod" not in sb.digest(live.c._story(), side_ctx(live.r))


def test_the_post_game_briefing_from_the_post_hof_fixture(live):
    """#357: after the Hall of Fame the log names what is left — the dex count, open side quests and what the National Pokédex needs — from the real game state."""
    from agent.story import side_ctx
    from knowledge import completion
    live.load("post_hof")
    ctx = side_ctx(live.r)
    assert ctx.game_clear and ctx.owned == live.r.read_pokedex()[0] and 0x89B not in ctx.flags          # the credits are done; the Sevii Islands are not reached
    text = completion.post_game_text(ctx.owned, bool(live.r.read_flag(completion.NATIONAL_DEX_FLAG)), live.c._story(), ctx)
    assert text.startswith("POST-GAME") and f"Pokédex {ctx.owned}/151" in text and "Sevii Islands (One Island)" in text
    listing = live.c._quest_tool("")
    assert "POST-GAME" in listing and "national_dex" in listing and f"needs 60 species caught (you have {ctx.owned})" in listing


def test_map_epoch_counts_warps_even_when_nobody_polls_the_map(live):
    """#391: leave a building and walk back in with NO read_current_map call in between — the epoch still advances by two; plain steps add nothing."""
    live.load("fullparty")                                   # inside a Pokémon Center, facing the door
    r, m = live.r, live.m
    before = r.map_epoch
    for _ in range(3):
        m.tap("Left")                                        # steps (and turns) on the Center's floor: no warp
    assert r.map_epoch == before
    live.load("fullparty")
    before = r.map_epoch
    for _ in range(6):
        m.tap("Down")                                        # out through the door ...
        m.tick(40)
    assert r.map_epoch == before + 1                         # one warp, never polled
    for _ in range(6):
        m.tap("Up")                                          # ... and back in
        m.tick(40)
    assert r.map_epoch == before + 2


def test_rematch_progress_is_read_from_the_real_flags(live):
    """#367: ladder progress from a real fixture (Misty beaten): two trainers already at their only party, three waiting for the VS Seeker — and the line says so."""
    from knowledge import rematches
    live.load("post_misty")
    st = rematches.status(live.r.read_flag)
    assert st["total"] == 221 and st["at_top"] >= 1 and st["waiting"].get(rematches.VS_SEEKER_FLAG, 0) >= 1
    assert rematches.line(live.r.read_flag).startswith("REMATCHES: ") and not live.r.read_flag(rematches.VS_SEEKER_FLAG)


def test_area_progress_is_read_from_the_real_flags(live):
    """#366: trainer / item / hidden-item flags per named area, from a real early fixture (Misty beaten) — and the S.S. Anne warning before HM01."""
    from knowledge import sweeps
    live.load("post_misty")
    p = sweeps.progress("Viridian Forest", live.r.read_flag)
    assert p["trainers"] == (1, 5) and p["items"][1] == 4                      # one forest trainer beaten on the way through
    assert sweeps.progress("Mt. Moon", live.r.read_flag)["trainers"][0] >= 1
    assert sweeps.progress("Rocket Hideout", live.r.read_flag)["items"][0] == 0   # story-conditional items are not counted as 'taken' from the start
    out = live.c._sweep_listing()
    assert "AREA SWEEPS started, not finished" in out and "Viridian Forest: 1/5 trainers" in out and "⚠ S.S. Anne" in out


def test_shop_buys_super_potions_at_vermilion_before_the_league(live):
    """8 badges, ¥2,328, no Potions at Vermilion's Mart: no Hyper / Max Potion is sold there and shop() bought nothing, twice, while the game text promised what the clerk sells."""
    live.load("vermilion")
    live.set_badges(0xFF)
    live.c.ltm.data["badges_earned"] = 8
    live.warp_to((9, 5))
    sb1 = live.m.read32(Addr.SAVEBLOCK1_PTR)
    for i in range(Addr.ITEMS_SLOTS):                                     # an empty Items pocket
        live.m.write16(sb1 + Addr.ITEMS_OFFSET + 4 * i, 0)
    live.give_balls(4, 51)
    live.set_money(2328)
    out = live.c._execute("shop", "{}")
    assert out.startswith("Bought 2× Super Potion (¥1400)"), out
    assert dict(live.r.read_items_pocket()).get(22) == 2 and live.r.read_money() == 928
    assert live.r.detect_context() == GameContext.OVERWORLD


def test_pacing_on_victory_road_2f_leaves_the_pocket_behind_the_arrow_mat_and_turns_and_walks(live):
    """Run 20261231-185229: grind() stood still through eight watchdog stops. (49,12)'s only neighbour is the arrow mat at (48,12), which fires on Down alone, and a short press in a new
    direction only turned the player, which read as a wall."""
    live.load("vr_2f_stuck")
    c = live.c
    live.strong_lead()
    live.warp_to((1, 40), 49, 12)
    c.tilemap.refresh()
    c._wander_dir = "Right"
    c._wander_step()
    assert (tuple(live.r.read_current_map()), tuple(live.r.read_player_pos())) == ((1, 40), (48, 12))

    live.warp_to((1, 40), 43, 9)
    c.tilemap.refresh()
    live.m.tap("Up")
    before = tuple(live.r.read_player_pos())
    c._wander_dir = "Left"
    if not c._wander_step():                          # a battle on the first step is a moved step too
        assert tuple(live.r.read_player_pos())[0] == before[0] - 1
