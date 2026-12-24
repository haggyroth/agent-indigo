"""use_move must not faint a Pokémon that is being caught (knowledge.catch_guard), legendaries need a stock of balls
(knowledge.one_shot / shopping), and no A press may answer a nickname box or type on the keyboard."""
from types import SimpleNamespace

from game.constants import Addr
from game.state import GameContext
from knowledge import catch_guard as cg
from knowledge.one_shot import legend_ball_stock, stock_up_first
from knowledge.shopping import compute_shopping_list, compute_stock_plan, shopping_summary, wants_ball_mart

# a L50 Wigglytuff-like attacker against a L50 Zapdos-like foe
USER = {"level": 50, "attack": 80, "sp_attack": 90, "types": ("NOR",), "hp_frac": 1.0}
FOE = {"defense": 90, "sp_defense": 95, "types": ("ELE", "FLY"), "hp": 160, "max_hp": 160}


def foe(hp, **kw):
    return {**FOE, "hp": hp, **kw}


def test_damage_follows_the_gen_three_formula():
    # physical, STAB: (2*50/5+2)=22; 40 power, attack 80*1.1=88 vs 90 defense: 88*40*22//90//50+2 = 19, x1.5 = 28
    assert cg.max_damage("Pound", USER, FOE) == 28
    assert cg.max_damage("Pound", USER, FOE, crit=True) == 57
    assert cg.max_damage("Thunder Shock", USER, FOE) < cg.max_damage("Pound", USER, FOE)     # Electric halved, Flying doubled, no STAB
    assert cg.max_damage("Pound", USER, {**FOE, "types": ("GHO",)}) == 0                     # immune


def test_special_moves_and_stages():
    assert cg.max_damage("Seismic Toss", USER, FOE) == 50
    assert cg.max_damage("Dragon Rage", USER, FOE) == 40
    assert cg.max_damage("False Swipe", USER, foe(1)) == 0
    assert cg.max_damage("Super Fang", USER, foe(100)) == 50
    assert cg.max_damage("Pound", {**USER, "attack_stage": 8}, FOE) > cg.max_damage("Pound", USER, FOE)
    assert cg.max_damage("Fury Swipes", USER, FOE) > cg.max_damage("Pound", USER, FOE)        # five hits
    assert cg.max_damage("Pound", USER, {**FOE, "types": ()}) > cg.max_damage("Pound", USER, FOE)   # unknown types: assume weak


def test_a_move_that_could_faint_a_target_is_named_and_others_are_safe():
    assert cg.loses_target("Pound", USER, foe(160), "one_shot") == ""
    assert "damage" in cg.loses_target("Pound", USER, foe(20), "one_shot")
    assert cg.loses_target("Pound", USER, foe(40), "one_shot")               # only a critical hit reaches 40: strict refuses
    assert cg.loses_target("Pound", USER, foe(40), "catching") == ""         # an ordinary catch is not held to that
    assert cg.loses_target("Growl", USER, foe(1), "one_shot") == ""
    assert cg.loses_target("Toxic", USER, foe(160), "one_shot")              # residual damage would get there
    assert cg.loses_target("Toxic", USER, foe(160), "catching") == ""
    assert cg.loses_target("Toxic", USER, foe(30), "catching")
    assert cg.loses_target("Roar", USER, foe(160), "roamer")
    assert cg.loses_target("Counter", USER, foe(160), "catching")
    assert cg.split_moves(["Pound", "Growl", ""], [10, 10, 0], USER, foe(20), "one_shot") == (["Growl"], ["Pound"])


def test_which_wild_pokemon_are_protected():
    kw = dict(shiny=False, roamer=False, owned=False, thrown=False, balls=5)
    zapdos = (145, (1, 95))
    assert cg.target_kind(*zapdos, **kw) == "one_shot"
    assert cg.target_kind(*zapdos, **{**kw, "owned": True}) == ""            # already registered: it may be fought
    assert cg.target_kind(16, (3, 19), **kw) == ""                           # a Pidgey nobody is catching
    assert cg.target_kind(16, (3, 19), **{**kw, "thrown": True}) == "catching"
    assert cg.target_kind(16, (3, 19), **{**kw, "thrown": True, "balls": 0}) == ""   # nothing left to catch it with
    assert cg.target_kind(16, (3, 19), **{**kw, "shiny": True}) == "shiny"
    assert cg.target_kind(243, (3, 24), **{**kw, "roamer": True}) == "roamer"


def test_the_refusal_says_what_to_do_instead():
    text = cg.refusal("Pound", "up to ~19 damage", "one_shot", "ZAPDOS", ["Growl"], balls=30)
    assert text.startswith("Refused: Pound") and "catch() (30 left)" in text and "Growl" in text
    assert "again" in cg.refusal("Pound", "x", "one_shot", "ZAPDOS", [], balls=0)


# ── the battle skill ────────────────────────────────────────────────────────────────────────────────────────────────
def _battle(hp=15, owned=False, balls=10, flags=0, thrown=0, species=145):
    from agent.lm_studio_client import AgentClient
    lead = SimpleNamespace(species_id=species, species_name="ZAPDOS", current_hp=hp, max_hp=160, personality=77, is_shiny=False)
    mine = {"species": 40, "level": 50, "attack": 80, "sp_attack": 90, "hp": 120, "max_hp": 120, "personality": 1}
    theirs = {"species": species, "defense": 90, "sp_defense": 95, "hp": hp, "max_hp": 160, "personality": 77}
    c = AgentClient.__new__(AgentClient)
    c.mgba = SimpleNamespace(read32=lambda a: flags if a == Addr.BATTLE_TYPE_FLAGS else 0)
    c.reader = SimpleNamespace(read_enemy_lead=lambda: lead, read_current_map=lambda: (1, 95), read_dex_owned=lambda s: owned,
                               read_bag=lambda: {2: balls} if balls else {}, read_party=lambda: [], detect_context=lambda: GameContext.IN_BATTLE,
                               read_battler=lambda i: dict(theirs if i else mine), read_active_battle_species=lambda: 40)
    c._wild_shiny = lambda: None
    c._battle_types = lambda: (("NOR",), ("ELE", "FLY"))
    c._battle_trapped = lambda: False
    c._advance_dialog = lambda: ""                          # the battle is already at its menu
    c._ball_thrown_at = thrown
    return c


def test_the_guard_refuses_a_knockout_of_an_uncaught_legendary():
    out = _battle()._catch_guard("Pound", ["Pound", "Growl"], [10, 10])
    assert out.startswith("Refused: Pound could lose the ZAPDOS") and "Growl" in out
    assert _battle()._catch_guard("Growl", ["Pound", "Growl"], [10, 10]) == ""
    assert _battle(owned=True)._catch_guard("Pound", ["Pound"], [10]) == ""
    assert _battle(flags=Addr.BATTLE_TYPE_TRAINER)._catch_guard("Pound", ["Pound"], [10]) == ""


def test_after_a_thrown_ball_an_ordinary_pokemon_is_protected_too():
    assert _battle(species=16)._catch_guard("Pound", ["Pound"], [10]) == ""
    assert "already threw a ball" in _battle(species=16, thrown=77)._catch_guard("Pound", ["Pound"], [10])


def test_with_no_balls_a_repeat_goes_through():
    c = _battle(balls=0)
    assert "call use_move('Pound') again" in c._catch_guard("Pound", ["Pound"], [10])
    assert c._catch_guard("Pound", ["Pound"], [10]) == ""


def test_running_from_a_legendary_is_refused_while_there_are_balls():
    assert "running loses it for good" in _battle()._flee_battle()
    c = _battle(balls=0)
    assert "call flee_battle() again" in c._flee_battle()


# ── balls ───────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_a_legendary_quest_asks_for_a_stock_first():
    assert legend_ball_stock({1: 1}) == 40 and legend_ball_stock({2: 3, 3: 4, 4: 50}) == 5
    assert "quantity=35" in stock_up_first("Zapdos", {2: 5}, 100_000)
    assert stock_up_first("Zapdos", {2: 30}, 100_000) == "" and stock_up_first("Zapdos", {1: 1}, 0) == ""     # the minimum, or a Master Ball
    assert "quantity=" in stock_up_first("Zapdos", {2: 20}, 100_000)                                         # 20 is no longer enough
    assert stock_up_first("Zapdos", {2: 5}, 3000).startswith("Not ready for Zapdos")                         # poor: a wall, never "go with what there is"


def test_the_shop_carries_forty_ultra_balls_while_a_legendary_is_uncaught():
    plain = {ln["item_id"]: ln["qty"] for ln in compute_shopping_list({}, 8, 500_000)["lines"]}
    hunting = {ln["item_id"]: ln["qty"] for ln in compute_shopping_list({}, 8, 500_000, legends=True)["lines"]}
    assert plain[2] == 20 and hunting[2] == 40
    sold = (2, 21, 23, 24)
    stock = {ln["item_id"]: ln["qty"] for ln in compute_stock_plan({4: 90}, 8, 200_000, sold, legends=True)["lines"]}
    assert stock[2] >= 40 and stock[21] > 0                                  # Poké Balls are no stock against a legendary
    assert "40× Ultra Ball" in shopping_summary({}, 8, 500_000, legends=True)
    assert wants_ball_mart(8, 100_000, {2: 2}, (14, 5)) and not wants_ball_mart(8, 100_000, {2: 30}, (14, 5))
    assert not wants_ball_mart(8, 100_000, {2: 2}, (12, 7)) and not wants_ball_mart(3, 100_000, {}, (14, 5))


# ── the nickname keyboard ───────────────────────────────────────────────────────────────────────────────────────────
def test_dialogue_advancing_never_types_on_the_keyboard():
    from agent.lm_studio_client import AgentClient
    from game.menu import MenuDriver
    taps = []
    mgba = SimpleNamespace(tap=lambda b: taps.append(b), tick=lambda n: None, read32=lambda a: Addr.NAMING_CB2, read8=lambda a: 0)
    reader = SimpleNamespace(detect_context=lambda: GameContext.IN_MENU)
    c = AgentClient.__new__(AgentClient)
    c.mgba, c.reader = mgba, reader
    assert c._advance_to_control(tries=10) == GameContext.IN_MENU
    assert "enter_name" in MenuDriver(mgba, reader).advance_dialog()
    assert taps == []


def test_a_gift_that_offers_a_nickname_is_declined_with_b(monkeypatch):
    """A watched run got an Eevee called AAAAAAAA: A advanced the text, answered YES and typed."""
    from agent.lm_studio_client import AgentClient
    taps, screen = [], {"ctx": GameContext.DIALOG_OPEN, "left": 3}

    def tap(b):
        taps.append(b)
        screen["left"] -= 1
        if not screen["left"]:
            screen["ctx"] = GameContext.OVERWORLD

    c = AgentClient.__new__(AgentClient)
    c.mgba = SimpleNamespace(tap=tap, tick=lambda n: None)
    c.reader = SimpleNamespace(read_current_map=lambda: (10, 11), detect_context=lambda: screen["ctx"], read_flag=lambda n: True)
    monkeypatch.setattr(AgentClient, "_menus", SimpleNamespace(choice_live=lambda: False, answer_prompt=lambda a: None))
    c._talk_to = lambda spots, open_only=False: open_only
    c._hideout_fight = lambda *a: None
    c._advance_to_control = lambda tries=10: None
    assert c._gift_errand("quest('eevee')", "map:10,11", (10, 11), (), 0x263, "the Eevee ball", False, ("no",)) is None
    assert taps and set(taps) == {"B"}


def test_safari_battle_text_is_not_the_menu_and_is_pressed_through():
    """0x80DD739 is text waiting for A: counted as the menu, a catching ball read as "broke free" while "Gotcha!" was on screen."""
    from agent.lm_studio_client import AgentClient
    from game.constants import Addr
    from game.state import GameContext

    assert Addr.CTRL_SAFARI_TEXT not in Addr.SAFARI_MENU
    state = {"ctrl": Addr.CTRL_SAFARI_TEXT, "presses": []}

    def tap(button):
        state["presses"].append(button)
        state["ctrl"] = Addr.CTRL_SAFARI_ACTION             # the text closes and the menu is up

    def hold(button, frames):
        state["presses"].append(f"hold {button}")
        state["ctrl"] = 0                                   # the turn was taken

    c = AgentClient.__new__(AgentClient)
    c.reader = SimpleNamespace(detect_context=lambda: GameContext.IN_BATTLE)
    c.mgba = SimpleNamespace(read32=lambda addr: state["ctrl"], read8=lambda addr: 0, write8=lambda addr, value: None,
                             tick=lambda frames: None, tap=tap, hold=hold)
    c._wait_idle = lambda: None
    assert c._safari_commit("ball") is True
    assert state["presses"] == ["A", "hold A"]              # one A for the text, one for the menu


def test_the_promise_mentions_the_critical_hit_it_leaves_out():
    """A Ditto was fainted by a move the line had called unable to faint it."""
    assert "critical hit" in cg.observation_line("catching", "Ditto", ["Headbutt"], [])
    assert "critical hit" not in cg.observation_line("one_shot", "Zapdos", ["Headbutt"], [])          # there the guard counts critical hits
