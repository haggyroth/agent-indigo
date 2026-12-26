"""Smaller faults from the December 2026 review: each test is a wrong answer the model was given, or a cap that did not hold."""
import re
from types import SimpleNamespace as NS

import pytest

from game.state import GameContext, PokemonStatus, can_battle, wiped_out


def mon(name="PIKACHU", sid=25, hp=20, level=20, egg=False, status="healthy", slot=0):
    return PokemonStatus(slot=slot, level=level, current_hp=hp, max_hp=20, status=status, species_id=sid, species_name=name, nickname="EGG" if egg else "",
                         move_names=["Tackle", "", "", ""], pp=[30, 0, 0, 0], is_egg=egg)


EGG = mon("TOGEPI", 175, level=5, egg=True, slot=1)


# ── an Egg has HP but cannot battle ──────────────────────────────────────────

def test_an_egg_is_never_a_fighter():
    from knowledge.matchup import roster, switch_options
    from knowledge.party import ace_index, boss_lead, lagging_mons, pick_finisher, travel_lead
    party = [mon(), EGG]
    assert can_battle(party[0]) and not can_battle(EGG)
    assert switch_options(party, 25) == "Nobody else is able to fight."
    assert "2 EGG (cannot battle)" in roster(party, 25, "RATTATA", 5)
    assert lagging_mons(party) == [] and pick_finisher(party, 0) is None
    egg_first = [mon("TOGEPI", 175, level=50, egg=True), mon(level=20)]
    assert ace_index(egg_first) == travel_lead(egg_first) == boss_lead(egg_first) == 1


def test_a_party_of_an_egg_and_the_fainted_is_a_whiteout():
    assert wiped_out([mon(hp=0), EGG])
    assert not wiped_out([mon(hp=1), EGG]) and not wiped_out([])                # an empty party is an unreadable one, not a loss


def test_an_egg_cannot_be_sent_to_the_front():
    pytest.importorskip("openai")
    from agent.lm_studio_client import AgentClient
    c = AgentClient.__new__(AgentClient)
    c.reader = NS(read_party=lambda: [mon(), EGG])
    assert "Egg" in c._set_lead("2")


# ── places are called by their own name ──────────────────────────────────────

def test_an_unnamed_map_is_not_called_a_pokemon_center():
    from knowledge.map_graph import MAP_KIND
    from knowledge.places import place_name
    assert place_name((14, 3)) == "Saffron City Gym"
    center = next(m for m, k in MAP_KIND.items() if k == "pokecenter")
    assert center == (5, 4) and place_name(center) == "Viridian City Pokémon Center"            # by its town, not by its map number
    assert place_name((99, 99)) == "map 99,99"


def test_the_eevee_text_agrees_with_the_shop_stock():
    import inspect
    pytest.importorskip("openai")
    from agent.skills import errands
    from knowledge.shopping import SOLD_STONES
    src = inspect.getsource(errands)
    assert {95, 96, 97} <= set(SOLD_STONES) and "sells none" not in src and "shop(item='Water Stone')" in src


# ── a loaded state never shows the Pokémon from before it ────────────────────

def test_a_slot_unreadable_after_a_load_does_not_show_the_old_timeline():
    from game.memory_reader import LeafGreenReader
    r = LeafGreenReader(NS(map_loads=0))
    good = mon("RAICHU", 26, level=74)
    r._mon_plausible = lambda _m: True
    r._with_fallback([good])
    broken = mon("BULBASAUR", 1, level=5)
    broken.valid = False
    assert r._with_fallback([broken])[0].species_name == "RAICHU"               # one bad frame in the same game: the last good read answers
    r.reset_caches()
    after = r._with_fallback([broken])[0]
    assert after.species_name == "BULBASAUR" and not after.valid and not after.stale


# ── retries, budgets ─────────────────────────────────────────────────────────

def test_the_sdk_does_not_retry_on_top_of_llm_retries():
    pytest.importorskip("openai")
    import inspect
    from agent.lm_studio_client import AgentClient
    assert re.search(r"OpenAI\([^)]*max_retries=0", inspect.getsource(AgentClient.__init__))


def test_a_token_budget_that_cannot_work_says_so_once(monkeypatch):
    pytest.importorskip("openai")
    import main
    said = []
    monkeypatch.setattr(main, "TOKEN_BUDGET", 1000)
    monkeypatch.setattr(main, "MAX_LLM_CALLS", 0)
    monkeypatch.setattr(main, "console", NS(print=lambda t: said.append(t)))
    run, client = main._RunState(), NS(llm_calls=0, total_tokens=0)
    assert main._guard_stop(run, client, 0.0, 0) is None and said == []          # nothing asked yet: no usage to report
    client.llm_calls = 1
    main._guard_stop(run, client, 0.0, 0)
    main._guard_stop(run, client, 0.0, 0)
    assert len(said) == 1 and "MAX_LLM_CALLS" in said[0]
    client.total_tokens = 1000
    assert main._guard_stop(run, client, 0.0, 0)[0] == "token_budget"


# ── a Full Restore also cures ────────────────────────────────────────────────

def test_a_full_restore_goes_to_a_statused_pokemon_at_full_hp():
    pytest.importorskip("openai")
    from agent.lm_studio_client import AgentClient
    c = AgentClient.__new__(AgentClient)
    party = [mon(), mon(status="paralyzed", slot=1)]
    assert c._pick_field_target(19, party, "") == 1
    assert c._pick_field_target(20, party, "") is None                          # a Max Potion does not cure
    assert c._pick_field_target(19, [mon(), mon(hp=3, slot=1), mon(status="asleep", slot=2)], "") == 1      # the hurt one first


# ── Yes/No boxes in a battle ─────────────────────────────────────────────────

class _Battle:
    """The battle's Yes/No box after a catch: its own cursor, B = no, A on YES opens the keyboard."""
    def __init__(self, caught=True, box=True):
        self.caught, self.box, self.cursor, self.naming, self.keys = caught, box, 0, False, []

    def read8(self, a):
        from game.constants import Addr
        return {Addr.BATTLE_COMM_STATE: int(self.box), Addr.BATTLE_YESNO_CURSOR: self.cursor}.get(a, 0)

    def read16(self, _a):
        return 0

    def read32(self, a):
        from game.constants import Addr
        return {Addr.GMAIN_CALLBACK2: Addr.NAMING_CB2 if self.naming else Addr.CB2_BATTLE,
                Addr.BATTLE_SCRIPT_PTR: Addr.SCRIPT_CAUGHT_NICKNAME if self.caught else 0}.get(a, 0)

    def tick(self, _n=1):
        pass

    def tap(self, key):
        self.keys.append(key)
        if self.box and key in ("Up", "Down"):
            self.cursor = int(key == "Down")
        elif self.box and key in ("A", "B"):
            self.naming, self.box = key == "A" and self.cursor == 0, False


def _in_battle(game):
    pytest.importorskip("openai")
    from agent.lm_studio_client import AgentClient
    c = AgentClient.__new__(AgentClient)
    c.mgba = game
    c.reader = NS(detect_context=lambda: GameContext.IN_BATTLE, read_exp_getter=lambda: None, read_party=lambda: [mon()], read_flag=lambda _f: False)
    c._gift_nick = None
    c._bill_scene_pending = lambda: False
    return c


def test_answer_prompt_answers_the_nickname_box():
    g = _Battle()
    out = _in_battle(g)._answer_prompt("yes")
    assert g.naming and "enter_name" in out
    g = _Battle()
    out = _in_battle(g)._answer_prompt("no")
    assert not g.naming and not g.box and out.startswith("Answered NO")


def test_answer_prompt_presses_nothing_when_no_box_is_open():
    g = _Battle(caught=False, box=False)
    out = _in_battle(g)._answer_prompt("yes")
    assert out.startswith("No Yes/No box is open") and g.keys == []             # A here would pick FIGHT


def test_advance_dialog_leaves_the_nickname_to_the_model():
    g = _Battle()
    c = _in_battle(g)
    c._wait_idle = lambda: None
    out = c._battle_settle()
    assert "answer_prompt('yes')" in out and g.box and not g.naming
    g.naming, g.box = True, False
    n = len(g.keys)
    assert "enter_name" in c._battle_settle() and len(g.keys) == n              # an A would type a letter
