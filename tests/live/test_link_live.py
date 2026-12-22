"""Two cores on a virtual link cable (#363): the lockstep runs both without deadlock, and the game's own Cable Club trades a Kadabra into an Alakazam between them."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from game import link

ROM = os.path.expanduser(os.environ.get("ROM_PATH", "~/mgba-http/Pokemon_LeafGreen.gba"))
ROOT = Path(__file__).resolve().parents[2]
needs_link = pytest.mark.skipif(not (link.available() and os.path.exists(ROM)), reason="needs the link module (python -m game._mgba_link_build), the main binding and the ROM")


@needs_link
def test_two_linked_cores_run_in_lockstep_without_deadlock():
    with link.TwoCoreLink(ROM) as pair:
        for i in range(12):                                       # many short runs: handing over between the cores is where a deadlock would show
            pair.run(100, timeout_ms=15000)
            a, b = pair.frame_counters()
            assert min(a, b) >= 100 * (i + 1) and abs(a - b) <= 8, (i, a, b, "old build? python -m game._mgba_link_build")   # after EVERY run: the core that is behind always runs next, so a lead cannot add up
        assert pair.sio_modes() == [2, 2]                         # the game's own boot code selected the multi-player (link cable) mode on both


@needs_link
def test_a_kadabra_trade_over_the_link_cable_evolves_into_alakazam(live, tmp_path):
    """Both players stand at the Viridian Pokémon Center 2F counter (the cable_club_counter recipe: Bulbasaur + Kadabra L30). The game's own Cable Club runs: link-up, seats, the trade screens, the
    trade evolution — nothing is written to memory but the staging."""
    proc = subprocess.run([sys.executable, str(ROOT / "tools" / "make_live_fixtures.py"), "--only", "cable_club_counter", "--out", str(tmp_path)],
                          capture_output=True, text=True, timeout=600, env={**os.environ, "LIVE_DIR": str(live.dir)})
    assert proc.returncode == 0, proc.stdout + proc.stderr
    with link.TwoCoreLink(ROM) as pair:
        pair.load_states(tmp_path / "cable_club_counter.ss1")
        assert pair.parties() == [[("Bulbasaur", 8), ("Kadabra", 30)]] * 2
        link.cable_club_trade(pair, give0=1, give1=1)
        assert pair.parties() == [[("Bulbasaur", 8), ("Alakazam", 30)]] * 2      # each side received a Kadabra, and a traded Kadabra evolves


@needs_link
def test_the_partner_trades_a_kadabra_back_as_an_alakazam_for_the_main_runtime(live, tmp_path):
    """The main runtime's own core (at the Pokémon Center 2F counter) is linked to a freshly loaded partner core: Kadabra goes over, evolves on the partner's side, and comes back for the Rattata it
    was traded for — then the link closes, the partner is gone and the main core steps on its own again."""
    proc = subprocess.run([sys.executable, str(ROOT / "tools" / "make_live_fixtures.py"), "--only", "cable_club_counter,partner_counter", "--out", str(tmp_path)],
                          capture_output=True, text=True, timeout=900, env={**os.environ, "LIVE_DIR": str(live.dir)})
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert live.m.load_state_file(str(tmp_path / "cable_club_counter.ss1"))
    live.m.tick(30)
    assert [(m.species_name, m.level) for m in live.r.read_party()] == [("Bulbasaur", 8), ("Kadabra", 30)]
    pair = link.TwoCoreLink.with_partner(live.m, ROM, str(tmp_path / "partner_counter.ss1"))
    try:
        link.trade_evolve(pair, give0=1, give1=1)
        partner_party = pair.parties()[1]
    finally:
        pair.close()
    assert [(m.species_name, m.level) for m in live.r.read_party()] == [("Bulbasaur", 8), ("Alakazam", 30)]
    assert partner_party == [("Bulbasaur", 8), ("Rattata", 5)]                       # the partner got its throwaway back
    assert tuple(live.r.read_current_map()) == (5, 5)
    frame = live.m.read32(0x030030F4)
    live.m.tick(30)
    assert live.m.read32(0x030030F4) == frame                                         # the main core runs alone again, on the field


@needs_link
@pytest.mark.parametrize("stray", ["none", "down", "a", "b_then_down"])
def test_leaving_the_trade_room_recovers_from_a_misplaced_cursor_or_an_open_menu(live, tmp_path, stray):
    """#487: `leave_trade_room` used to press a fixed script that assumed the cursor sat on slot 0. With ONE core's cursor a step off (or its SUMMARY/TRADE menu open) the same keys opened a
    Pokémon's summary screen on that core (callback 0x08137ec1) while its partner waited on the trade screen for ever. It now reads each core's cursor and sub-menu from RAM and steers."""
    proc = subprocess.run([sys.executable, str(ROOT / "tools" / "make_live_fixtures.py"), "--only", "cable_club_counter", "--out", str(tmp_path)],
                          capture_output=True, text=True, timeout=600, env={**os.environ, "LIVE_DIR": str(live.dir)})
    assert proc.returncode == 0, proc.stdout + proc.stderr
    with link.TwoCoreLink(ROM) as pair:
        pair.load_states(tmp_path / "cable_club_counter.ss1")
        link.enter_trade_room(pair)
        pair.run(300)
        assert [link.trade_menu_state(c) for c in pair.clients] == [(link.CB_MAIN_MENU, 0)] * 2          # the fresh screen: main menu, cursor on slot 0
        if stray == "down":
            pair.press(link.DOWN, 0, hold=6, rest=40)
        elif stray == "a":
            pair.press(link.A, 0, hold=6, rest=40)                                                      # core 0's SUMMARY / TRADE menu is open
            assert link.trade_menu_state(pair.clients[0])[0] == link.CB_SELECTED_MON
        elif stray == "b_then_down":
            pair.press(link.DOWN, link.DOWN, hold=6, rest=40)
            pair.press(link.LEFT, 0, hold=6, rest=40)
        link.leave_trade_room(pair)
        assert all(m != link.TRADE_CENTER for m in pair.maps())                                          # both are back upstairs, the link closed by the game


def _offset(pair) -> int:
    return (pair._link.link_scanline(1) - pair._link.link_scanline(0)) % 228


@needs_link
@pytest.mark.parametrize("start", [1, 60, 131])                                   # frames the main core has run on before it links: the offset must not depend on them
def test_the_partner_keeps_its_place_in_the_frame_for_the_whole_visit(live, tmp_path, monkeypatch, start):
    """LeafGreen's link code has a race: a slave that goes live inside LinkMain1 (a ~100-cycle window around scanline 200) handles the last packet of the connection before it again, leaves the
    next one early, and both games show "Communication error". Two threads made the partner's place in the frame a new dice roll per link, so a trade failed now and then. It must stay the same."""
    proc = subprocess.run([sys.executable, str(ROOT / "tools" / "make_live_fixtures.py"), "--only", "cable_club_counter,partner_counter", "--out", str(tmp_path)],
                          capture_output=True, text=True, timeout=900, env={**os.environ, "LIVE_DIR": str(live.dir)})
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert live.m.load_state_file(str(tmp_path / "cable_club_counter.ss1"))
    live.m.tick(start)
    seen, press = set(), link.TwoCoreLink.press

    def probe(self, *a, **k):
        press(self, *a, **k)
        seen.add(_offset(self))

    monkeypatch.setattr(link.TwoCoreLink, "press", probe)
    pair = link.TwoCoreLink.with_partner(live.m, ROM, str(tmp_path / "partner_counter.ss1"))
    try:
        link.trade_evolve(pair, give0=1, give1=1)                                 # nine connections in all, each with its chance to hit the window
    finally:
        pair.close()
    assert all(abs(d - link.PARTNER_LEAD) <= 10 for d in seen), sorted(seen)


@needs_link
def test_a_communication_error_is_undone_and_the_next_try_works(live, tmp_path, monkeypatch):
    """The game's own error screen, raised after the first trade (the Pokémon is with the partner and the game has saved): the tool goes back to the counter with the party and the cartridge save of
    before the link-up. It used to answer "close_menus / advance_dialog, then try again", which cannot leave that screen: the run was stuck for good."""
    from game.constants import Addr
    proc = subprocess.run([sys.executable, str(ROOT / "tools" / "make_live_fixtures.py"), "--only", "cable_club_counter,partner_counter", "--out", str(tmp_path)],
                          capture_output=True, text=True, timeout=900, env={**os.environ, "LIVE_DIR": str(live.dir)})
    assert proc.returncode == 0, proc.stdout + proc.stderr
    monkeypatch.setenv("PARTNER_STATE", str(tmp_path / "partner_counter.ss1"))
    monkeypatch.setattr(link, "FAILURE_DIR", tmp_path / "failures")
    sav = tmp_path / "work.sav"                                                    # a cartridge file of our own to watch: the runtime's is a private copy (main.build_runtime)
    shutil.copyfile(live.dir / "work.sav", sav)
    assert live.m.load_save(str(sav))
    assert live.m.load_state_file(str(tmp_path / "cable_club_counter.ss1"))
    live.m.tick(30)
    before, saves, cartridge = live.r.read_party(), live.m.read32(Addr.SAVE_COUNTER), sav.read_bytes()
    real = link.trade_evolve
    during = {}

    def broken(pair, give0, give1):
        link.enter_trade_room(pair)
        link.swap(pair, give0, give1)
        during.update(party=[m.species_name for m in live.r.read_party()], saves=live.m.read32(Addr.SAVE_COUNTER), cartridge=sav.read_bytes())
        live.m.write8(0x03003FB0 + 0x11, 1)                                        # gLink.badChecksum: what the race ends in; the game does the rest
        pair.run(60)

    monkeypatch.setattr(link, "trade_evolve", broken)
    out = live.c._execute("trade_evolve", '{"pokemon": "2"}')
    assert during["party"] == ["Bulbasaur", "Rattata"] and during["saves"] > saves and during["cartridge"] != cartridge      # it really was half-way, and saved
    assert "communication error" in out and "nothing was traded" in out, out
    assert [(m.personality, m.species_name) for m in live.r.read_party()] == [(m.personality, m.species_name) for m in before]
    assert live.r.detect_context().name == "OVERWORLD" and tuple(live.r.read_current_map()) == (5, 5)
    assert live.m.read32(Addr.SAVE_COUNTER) == saves and sav.read_bytes() == cartridge        # a newer save left behind would win at "Continue"
    monkeypatch.setattr(link, "trade_evolve", real)
    out = live.c._execute("trade_evolve", '{"pokemon": "2"}')
    assert "evolved into Alakazam" in out, out
