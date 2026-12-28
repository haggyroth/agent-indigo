"""The wild / trainer label and the foe's name belong to the battle at hand, also when one step ends a battle and starts the next (main._identify_foe)."""
from types import SimpleNamespace as NS

import pytest

pytest.importorskip("openai")

import main  # noqa: E402
from game.constants import Addr  # noqa: E402


def _tick(run, flags, foe, began=False):
    client = NS(_current_opponent="")
    main._identify_foe(run, client, NS(read32=lambda a: flags if a == Addr.BATTLE_TYPE_FLAGS else 0), NS(read_enemy_lead=lambda: foe and NS(species_name=foe)), began)
    return client._current_opponent


def test_a_second_battle_in_the_same_step_gets_its_own_label():
    run = NS(battle_is_trainer=False, current_enemy="")
    _tick(run, 0x0C, "Rattata", began=True)
    assert run.battle_is_trainer
    assert _tick(run, 0x04, "Zubat") == "ZUBAT"                       # the step ended with a wild Pokémon in front: no tick on the field in between
    assert not run.battle_is_trainer and run.current_enemy == "ZUBAT"


def test_a_foe_not_loaded_yet_keeps_the_name_only_within_a_battle():
    run = NS(battle_is_trainer=False, current_enemy="ONIX")
    _tick(run, 0x0C, None)
    assert run.current_enemy == "ONIX"
    _tick(run, 0x0C, None, began=True)
    assert run.current_enemy == ""
