"""The TRADE EVOLUTION line: shown while a Kadabra / Machoke / Graveler / Haunter is on the team AND trade_evolve can actually run (no nudge into a dead end)."""
from types import SimpleNamespace

import pytest

pytest.importorskip("openai")
from agent import observation  # noqa: E402
from agent.skills import linkpartner  # noqa: E402
from knowledge.trade_evolution import trade_evolution_nudge  # noqa: E402

GRAVELER, GEODUDE, GOLEM = 75, 74, 76


def test_one_line_names_the_mon_the_tool_and_the_gain():
    line = trade_evolution_nudge([("Rocky", "Rocky the Graveler", 31, "Golem", 95)], True)
    assert "Rocky the Graveler (L31) -> Golem" in line and "trade_evolve('Rocky')" in line and "+95" in line and "Do the others" not in line


def test_several_candidates_are_all_named_and_the_first_is_the_example():
    line = trade_evolution_nudge([("Rocky", "Rocky the Graveler", 31, "Golem", 95), ("Kadabra", "Kadabra", 36, "Alakazam", 90)], True)
    assert "Rocky the Graveler (L31) -> Golem" in line and "Kadabra (L36) -> Alakazam" in line and "trade_evolve('Rocky')" in line and "Do the others" in line


def test_nothing_without_a_candidate_or_when_the_trade_cannot_run():
    assert trade_evolution_nudge([], True) == ""
    assert trade_evolution_nudge([("Rocky", "Rocky the Graveler", 31, "Golem", 95)], False) == ""


def test_ready_needs_the_pokedex_a_second_mon_the_link_module_and_the_partner_save(tmp_path, monkeypatch):
    from game import link
    save = tmp_path / "partner_counter.ss1"
    monkeypatch.setenv("PARTNER_STATE", str(save))
    monkeypatch.setattr(link, "available", lambda: True)
    assert not linkpartner.trade_evolve_ready(2, True)               # no partner save yet
    save.write_bytes(b"x")
    assert linkpartner.trade_evolve_ready(2, True)
    assert not linkpartner.trade_evolve_ready(1, True)               # a lone Pokémon has nobody to link with
    assert not linkpartner.trade_evolve_ready(2, False)              # Oak has not given the Pokédex
    monkeypatch.setattr(link, "available", lambda: False)
    assert not linkpartner.trade_evolve_ready(2, True)


def _tick(party, dex=True):
    return SimpleNamespace(state=SimpleNamespace(party=party), reader=SimpleNamespace(read_flag=lambda f: dex))


def _mon(sid, name, level=30, nick=""):
    return SimpleNamespace(species_id=sid, species_name=name, nickname=nick, level=level)


def test_the_observation_line_reads_the_party(tmp_path, monkeypatch):
    from game import link
    save = tmp_path / "p.ss1"
    save.write_bytes(b"x")
    monkeypatch.setenv("PARTNER_STATE", str(save))
    monkeypatch.setattr(link, "available", lambda: True)
    party = [_mon(1, "Bulbasaur"), _mon(GRAVELER, "Graveler", 31, "Rocky")]
    line = observation._trade_evolution_line(_tick(party))
    assert "Rocky the Graveler (L31) -> Golem" in line and "trade_evolve('Rocky')" in line
    plain = observation._trade_evolution_line(_tick([_mon(1, "Bulbasaur"), _mon(64, "Kadabra", 30, "KADABRA")]))
    assert "Kadabra (L30) -> Alakazam" in plain and " the " not in plain.split("evolve only")[0]
    assert observation._trade_evolution_line(_tick([_mon(1, "Bulbasaur"), _mon(GEODUDE, "Geodude")])) == ""   # Geodude evolves by level, not trade
    assert observation._trade_evolution_line(_tick(party, dex=False)) == ""
