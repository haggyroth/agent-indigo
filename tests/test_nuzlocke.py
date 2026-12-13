"""RUN_MODE and the Nuzlocke rules: the pure judgement, the ledger that cannot be rewound, and the run against a fake game."""
import importlib
from types import SimpleNamespace

import pytest

from game.constants import Addr
from game.state import GameContext
from knowledge import nuzlocke as rules
from knowledge import run_modes, sweeps
from knowledge.nuzlocke_areas import AREA_OF_MAP
from knowledge.run_modes import NuzlockeOptions
from memory.nuzlocke_ledger import NuzlockeLedger

OPTS = NuzlockeOptions()
ROUTE_1, MT_MOON_1F, MT_MOON_B1F = (3, 19), (1, 1), (1, 2)
PIDGEY, PIDGEOTTO, RATTATA, SNORLAX = 16, 17, 19, 143


# ── modes ────────────────────────────────────────────────────────────────────────────────────────

def test_run_mode_and_the_older_run_goal():
    assert run_modes.resolve_mode("", "") == "hall_of_fame"
    assert run_modes.resolve_mode("", "completion") == "completionist"
    assert run_modes.resolve_mode(" Nuzlocke ", "") == "nuzlocke"
    assert run_modes.resolve_mode("completionist", "completion") == "completionist"
    for bad in (("nuzlock", ""), ("", "everything"), ("nuzlocke", "completion"), ("hall_of_fame", "completion")):
        with pytest.raises(ValueError):
            run_modes.resolve_mode(*bad)


def test_a_mistyped_run_mode_stops_startup(monkeypatch):
    import config
    monkeypatch.setenv("RUN_MODE", "nuzloke")
    with pytest.raises(SystemExit):
        importlib.reload(config)
    monkeypatch.setenv("RUN_MODE", "nuzlocke")
    monkeypatch.setenv("NUZLOCKE_LEVEL_CAP", "true")
    cfg = importlib.reload(config)
    assert (cfg.RUN_MODE, cfg.RUN_GOAL, cfg.NUZLOCKE_OPTIONS.level_cap, cfg.NUZLOCKE_OPTIONS.dupes) == ("nuzlocke", "hall_of_fame", True, True)
    monkeypatch.delenv("RUN_MODE")
    monkeypatch.delenv("NUZLOCKE_LEVEL_CAP")
    importlib.reload(config)


def test_only_a_nuzlocke_hides_tools_and_the_prompt_states_the_options():
    assert run_modes.hidden_tools("nuzlocke") == {"save_state", "load_state", "link_trade"}
    assert not run_modes.hidden_tools("hall_of_fame") and not run_modes.hidden_tools("completionist")
    text = run_modes.rules_text(OPTS)
    assert "Dupes clause" in text and "Shiny clause" in text and "Level cap" not in text and "No Bag items" not in text
    strict = run_modes.rules_text(NuzlockeOptions(dupes=False, shiny=False, level_cap=True, battle_items=False))
    assert "Dupes" not in strict and "Shiny" not in strict and "Level cap" in strict and "No Bag items" in strict


# ── rules ────────────────────────────────────────────────────────────────────────────────────────

def test_every_floor_of_a_dungeon_is_one_area():
    assert rules.area_of(MT_MOON_1F) == rules.area_of(MT_MOON_B1F) == "Mt. Moon"
    assert rules.area_of(ROUTE_1) == "Route 1" and rules.area_of((99, 9)) == "map 99/9"
    assert len(set(AREA_OF_MAP.values())) > 50


def test_first_encounter_and_the_clauses():
    judge = lambda **kw: rules.judge(**{"area": "Route 1", "pid": 7, "species_id": PIDGEY, "recorded": None, "owned_families": set(), "shiny": False, "static": False,
                                        "options": OPTS, **kw})
    first = judge()
    assert first.catch and first.claims
    spent = {"pid": 1, "species": "RATTATA", "level": 3}
    assert not judge(recorded=spent).catch
    assert judge(recorded={**spent, "pid": 7}).catch                                   # the encounter itself, seen again
    dupe = judge(owned_families={PIDGEY}, species_id=PIDGEOTTO)                        # an evolution of something caught
    assert not dupe.catch and not dupe.claims
    assert judge(owned_families={PIDGEY}, options=NuzlockeOptions(dupes=False)).claims
    shiny = judge(recorded=spent, shiny=True)
    assert shiny.catch and not shiny.claims
    assert not judge(recorded=spent, shiny=True, options=NuzlockeOptions(shiny=False)).catch
    static = judge(recorded=spent, static=True, species_id=SNORLAX)
    assert static.catch and not static.claims


def test_the_level_cap_follows_the_next_leader():
    assert rules.level_cap(0) == 14                                                    # Brock's Onix
    assert rules.level_cap(0b1) == 21
    assert rules.level_cap(0xFF) == 63                                                 # the Champion


# ── the ledger ───────────────────────────────────────────────────────────────────────────────────

def test_the_ledger_survives_a_reload_and_has_no_way_back(tmp_path):
    led = NuzlockeLedger("run", tmp_path)
    led.start()
    led.record_encounter("Route 1", 7, "PIDGEY", 3)
    led.record_encounter("Route 1", 8, "RATTATA", 4)                                   # the first one stands
    assert led.record_death(7, "Birdie", "PIDGEY", 5, "Route 2") and not led.record_death(7, "Birdie", "PIDGEY", 5, "Route 2")
    led.end("blackout")
    led.end("something else")
    again = NuzlockeLedger("run", tmp_path)
    assert again.started and again.over == "blackout" and again.is_dead(7) and again.encounter("Route 1")["species"] == "PIDGEY"
    assert not any(hasattr(again, n) for n in ("remove", "revive", "reset", "undo"))


def test_a_damaged_ledger_is_an_error_never_a_fresh_start(tmp_path):
    (tmp_path / "run.json").write_text("{broken")
    with pytest.raises(ValueError):
        NuzlockeLedger("run", tmp_path)


# ── the run against a fake game ──────────────────────────────────────────────────────────────────
pytest.importorskip("openai")
from agent.nuzlocke import NuzlockeRun  # noqa: E402


def mon(pid=1, hp=20, level=5, species=PIDGEY, name="PIDGEY", nickname="", shiny=False):
    return SimpleNamespace(personality=pid, current_hp=hp, max_hp=20, level=level, species_id=species, species_name=name, nickname=nickname, valid=True, is_egg=False, is_shiny=shiny)


class Game:
    """The reads NuzlockeRun makes."""

    def __init__(self):
        self.party = [mon()]
        self.bag = {4: 5}
        self.foe = None
        self.flags = 0
        self.map = ROUTE_1
        self.owned = set()
        self.badges = 0
        self.client = SimpleNamespace(read32=lambda addr: self.flags)

    read_party = lambda self: self.party
    read_bag = lambda self: self.bag
    read_current_map = lambda self: self.map
    read_enemy_lead = lambda self: self.foe
    read_dex_owned_ids = lambda self: self.owned
    read_key_items = lambda self: []
    read_badges = lambda self: (bin(self.badges).count("1"), self.badges)
    detect_context = lambda self: GameContext.IN_BATTLE if self.foe else GameContext.OVERWORLD


def a_run(tmp_path, game=None, options=OPTS):
    game = game or Game()
    return game, NuzlockeRun(game, NuzlockeLedger("run", tmp_path), options)


def test_nothing_counts_before_the_first_poke_balls(tmp_path):
    game, run = a_run(tmp_path)
    game.bag, game.party = {}, [mon(hp=0)]
    assert run.tick() == [] and not run.ledger.started and not run.ledger.deaths
    assert run.refuse_catch() == "" and run.refuse_item(24, in_battle=False) == ""


def test_a_faint_is_a_death_even_after_something_heals_it(tmp_path):
    game, run = a_run(tmp_path)
    game.party = [mon(pid=1, hp=0, nickname="Birdie"), mon(pid=2)]
    assert any("Birdie" in line and "DIED" in line for line in run.tick())
    game.party[0].current_hp = 20
    assert run.tick() == [] and run.is_dead(game.party[0]) and not run.over
    assert [p.personality for p in run.dead_in(game.party)] == [1]
    assert "DEAD in your party: Birdie" in run.line(game.party, in_battle=False)


def test_a_wipe_ends_the_run(tmp_path):
    game, run = a_run(tmp_path)
    game.party = [mon(pid=1, hp=0), mon(pid=2, hp=0)]
    assert any("NUZLOCKE OVER" in line for line in run.tick())
    assert run.over and len(run.ledger.deaths) == 2


def test_the_first_encounter_is_recorded_by_the_poll_and_the_second_is_refused(tmp_path):
    game, run = a_run(tmp_path)
    game.foe = mon(pid=100, species=RATTATA, name="RATTATA", level=3)
    run.tick()
    assert run.ledger.encounter("Route 1")["species"] == "RATTATA"
    assert run.protected_encounter() and run.refuse_catch() == ""
    game.foe = mon(pid=101)
    assert not run.protected_encounter() and "already used" in run.refuse_catch()


def test_trainers_are_not_encounters_and_snorlax_is_free(tmp_path):
    game, run = a_run(tmp_path)
    run.tick()
    game.foe, game.flags = mon(pid=100), Addr.BATTLE_TYPE_TRAINER
    assert run.encounter() is None and not run.protected_encounter() and not run.ledger.data["areas"]
    game.foe, game.flags = mon(pid=101, species=SNORLAX, name="SNORLAX"), 0
    assert run.encounter().catch and not run.ledger.data["areas"]


def test_items_and_the_level_cap(tmp_path):
    game, run = a_run(tmp_path, options=NuzlockeOptions(level_cap=True, battle_items=False))
    run.tick()
    assert "Revive" in run.refuse_item(24, in_battle=False) and run.refuse_item(13, in_battle=False) == ""
    assert run.refuse_item(13, in_battle=True) and run.refuse_item(4, in_battle=True) == ""
    game.party = [mon(pid=1, level=20), mon(pid=2, level=10)]
    cap, over = run.over_cap(game.party)
    assert cap == 14 and [p.personality for p in over] == [1]
    assert a_run(tmp_path, options=OPTS)[1].over_cap(game.party) == (0, [])


# ── the skills and the loop ──────────────────────────────────────────────────────────────────────

def test_the_client_refuses_state_tools_and_everything_after_the_end(tmp_path):
    from agent.lm_studio_client import AgentClient
    game, run = a_run(tmp_path)
    client = AgentClient.__new__(AgentClient)
    client.run_mode, client.nuzlocke = "nuzlocke", run
    client.reader = game
    assert "no save states" in client._refused_by_rules("load_state") and "no save states" in client._refused_by_rules("save_state")
    assert client._refused_by_rules("use_move") == ""
    game.party = [mon(hp=0)]
    assert client._refused_by_rules("use_move").startswith("NUZLOCKE OVER")
    plain = AgentClient.__new__(AgentClient)
    assert plain._refused_by_rules("load_state") == ""                                 # every other run keeps its states


def test_no_code_flees_or_fights_a_catchable_encounter(tmp_path):
    from agent.skills.battle import BattleMixin
    from agent.skills.overworld import OverworldMixin
    game, run = a_run(tmp_path)
    run.tick()
    game.foe = mon(pid=100)
    host = BattleMixin()
    host.nuzlocke = run
    assert host._protected_wild() and not BattleMixin()._protected_wild()
    grinder = OverworldMixin()
    grinder._protected_wild = host._protected_wild
    assert grinder._grind_auto_ok({"auto_left": 5, "catch": False}, False, game.party) is False


def test_the_dead_are_boxed_into_the_last_box_and_never_withdrawn(tmp_path):
    from agent.skills.pc import BOX_COUNT, BOX_SLOTS, PCMixin, pick_grave_box
    assert pick_grave_box({}) == BOX_COUNT - 1 and pick_grave_box({BOX_COUNT - 1: BOX_SLOTS}) == BOX_COUNT - 2
    assert pick_grave_box({b: BOX_SLOTS for b in range(BOX_COUNT)}) is None
    game, run = a_run(tmp_path)
    game.party = [mon(pid=1, hp=0), mon(pid=2)]
    run.tick()
    game.read_boxes = lambda: [{"box": 13, "slot": 0, "species_id": PIDGEY, "species_name": "PIDGEY", "nickname": "Birdie", "level": 5, "personality": 1, "move_names": []}]
    pc = PCMixin()
    pc.nuzlocke, pc.reader = run, game
    assert "is dead" in pc._pc_withdraw("Birdie")


# ── entering and leaving the mode ────────────────────────────────────────────────────────────────

def test_a_nuzlocke_starts_from_a_new_game_or_its_own_journal(tmp_path):
    import main
    from memory.long_term import LongTermMemory
    ltm = LongTermMemory(path=tmp_path / "p.json")
    root = tmp_path / "nuzlocke"
    with pytest.raises(main.StartPointError, match="new game"):
        main._start_mode("nuzlocke", ltm, None, False, root, OPTS)
    run = main._start_mode("nuzlocke", ltm, None, True, root, OPTS)
    assert ltm.data["run_mode"] == "nuzlocke" and ltm.data["nuzlocke_id"] == run.ledger.data["id"]
    assert main._start_mode("nuzlocke", ltm, None, False, root, OPTS).ledger.data["id"] == run.ledger.data["id"]
    with pytest.raises(main.StartPointError, match="Nuzlocke run"):
        main._start_mode("hall_of_fame", ltm, None, False, root, OPTS)
    run.ledger.start()
    run.ledger.end("blackout")
    with pytest.raises(main.StartPointError, match="over"):
        main._start_mode("nuzlocke", ltm, None, False, root, OPTS)
    with pytest.raises(main.StartPointError, match="ledger"):
        main._start_mode("nuzlocke", ltm, None, False, tmp_path / "elsewhere", OPTS)
    other = LongTermMemory(path=tmp_path / "q.json")
    assert main._start_mode("completionist", other, None, False, root, OPTS) is None and other.data["run_mode"] == "completionist"
    assert main.exit_code("nuzlocke_over") == 0


# ── gym trainers the Leader's script marks beaten ────────────────────────────────────────────────

def test_a_gym_trainer_counts_only_if_fought_before_the_badge(tmp_path):
    from agent import ra
    assert sweeps.GYM_TRAINER_FLAGS[0] == (1422,) and len(sweeps.GYM_TRAINER_FLAGS[7]) == 8
    everything = lambda n: True                                                        # after set_gym_trainers, every flag is set
    assert sweeps.gym_trainers_beaten_now(0xFF, everything) == set()
    assert sweeps.gym_trainers_beaten_now(0xFF & ~0b10, everything) == set(sweeps.GYM_TRAINER_FLAGS[1])

    def check(badges, fought):
        reader = SimpleNamespace(read_flag=everything, read_badges=lambda: (0, badges))
        return ra.make_check(reader, SimpleNamespace(data={"gym_fought": fought, "milestones": []}))

    cerulean = list(sweeps.GYM_TRAINER_FLAGS[1])
    assert check(0xFF, [])(("sweep_trainers", "Cerulean Gym")) is False
    assert check(0xFF, [])(("trainer", (1422,))) is False
    assert check(0xFF, cerulean)(("sweep_trainers", "Cerulean Gym")) is True
    assert check(0xFF, [1422])(("trainer", (1422,))) is True
    assert check(0, [])(("sweep_trainers", "Cerulean Gym")) is True                    # badge not held: the flag is the truth
    assert check(0xFF, [])(("trainer", (1300,))) is True                              # not a gym trainer
