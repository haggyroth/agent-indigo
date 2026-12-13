"""The Nuzlocke rules against the real game: a catch refused and a catch allowed, a death buried through the real PC, and a real whiteout ending the run."""

from game.constants import Addr
from game.state import GameContext
from knowledge.run_modes import NuzlockeOptions


def _nuzlocke(live, monkeypatch, tmp_path, used_areas=False):
    """Attach a started Nuzlocke run to the shared client; monkeypatch detaches it after the test."""
    from agent.nuzlocke import NuzlockeRun
    from knowledge.nuzlocke_areas import AREA_OF_MAP
    from memory.nuzlocke_ledger import NuzlockeLedger
    ledger = NuzlockeLedger("live", tmp_path)
    ledger.start()
    if used_areas:                                       # every area spent: no encounter on the way is the model's to decide
        for area in set(AREA_OF_MAP.values()):
            ledger.record_encounter(area, 1, "Rattata", 2)
    run = NuzlockeRun(live.r, ledger, NuzlockeOptions())
    monkeypatch.setattr(live.c, "nuzlocke", run)
    monkeypatch.setattr(live.c, "run_mode", "nuzlocke")
    return run


def test_a_spent_area_refuses_the_ball_and_a_fresh_one_allows_the_catch(live, monkeypatch, tmp_path):
    live.load("threemon")
    run = _nuzlocke(live, monkeypatch, tmp_path, used_areas=True)
    monkeypatch.setattr(run.reader, "read_dex_owned_ids", lambda: set())      # no dupes clause in the way, whatever this patch of grass holds
    assert live.wild_battle()
    balls = live.c._ball_count()
    out = live.c._catch("Mr. Zap!")
    assert out.startswith("NUZLOCKE") and "already used" in out and live.c._ball_count() == balls, out

    run.ledger.data["areas"].clear()
    assert "nickname" in live.c._catch("")
    for _ in range(10):
        live.set_foe_hp(1)
        out = live.c._catch("Mr. Zap!")
        if "Gotcha" in out:
            break
    assert "Gotcha" in out, out
    assert [rec["caught"] for rec in run.ledger.data["areas"].values()] == [True]


def test_a_dead_pokemon_is_boxed_by_heal_and_stays_there(live, monkeypatch, tmp_path):
    live.load("threemon")
    run = _nuzlocke(live, monkeypatch, tmp_path, used_areas=True)
    victim = live.r.read_party()[1]
    live.m.write16(Addr.PARTY_DATA + 100 + 0x56, 0)
    assert any("DIED" in line for line in run.tick())
    out = live.c._heal()
    assert "Buried" in out, out
    assert victim.personality not in [p.personality for p in live.r.read_party()] and len(live.r.read_party()) == 2
    boxed = live.r.read_boxes()
    assert [(m["box"], m["personality"]) for m in boxed] == [(13, victim.personality)]
    assert "is dead" in live.c._execute("pc", '{"action": "withdraw", "pokemon": "14:0"}')
    assert live.r.detect_context() == GameContext.OVERWORLD


def test_a_real_whiteout_ends_the_run(live, monkeypatch, tmp_path):
    import main
    live.load("threemon")
    run = _nuzlocke(live, monkeypatch, tmp_path)
    assert live.wild_battle()
    for slot in (1, 2):
        live.m.write16(Addr.PARTY_DATA + 100 * slot + 0x56, 0)
    move = live.r.read_party()[0].move_names[0]

    def step(_observation, _screenshot=None):
        if live.r.detect_context() == GameContext.IN_BATTLE:
            live.set_foe_hp(999)                          # it must survive long enough to hit back
            if live.r.read_party()[0].current_hp > 1:     # leave the lead one hit from fainting (the battle copy of its stats is made during the intro, so keep at it)
                live.m.write16(Addr.PARTY_DATA + 0x56, 1)
                live.m.write16(Addr.BATTLE_MON0_SPECIES + 0x28, 1)
            live.c._execute("use_move", f'{{"move": "{move}"}}')
        else:
            live.c._execute("advance_dialog", "{}")
        return "", ["use_move"]
    monkeypatch.setattr(live.c, "step", step)
    result = main.run_episode(live.rt, max_steps=30, verbose=False)
    assert result.reason == "nuzlocke_over" and not result.passed, result.summary()
    assert run.over and len(result.nuzlocke["deaths"]) >= 2
