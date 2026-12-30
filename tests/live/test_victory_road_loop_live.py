"""The stretch between badge 8 and the Elite Four: grind() trains in Victory Road 2F's east pocket, its heals walk straight to the Plateau's Center, and every wild battle is the model's."""
import pytest

from game.state import GameContext

POCKET_MAP, PLATEAU_TOWN, PLATEAU_CENTER = (1, 40), (3, 9), (13, 0)


def _on_the_plateau(live):
    """A team from a run that has been to the Indigo Plateau, standing in the town."""
    live.load("vr_2f_after_plateau")
    live.warp_to(PLATEAU_TOWN, 11, 8)


def _trainee(live) -> str:
    """The lowest party member: training it is what the watched run did."""
    return min(live.r.read_party(), key=lambda p: p.level).species_name


def _grind(live) -> str:
    live.heal_hp()
    name = _trainee(live)
    level = min(p.level for p in live.r.read_party()) + 3
    return live.c._execute("grind", f'{{"pokemon": "{name}", "level": {level}}}')


@pytest.mark.parametrize("start", ["the Plateau", "floor one"])
def test_grind_goes_to_the_pocket_and_hands_over_the_battle(live, start, monkeypatch):
    if start == "floor one":
        live.load("vr1f_wedged")
    else:
        _on_the_plateau(live)
    monkeypatch.setattr(live.c, "_auto_fight", lambda: pytest.fail("fought for the model"))
    out = ""
    for _ in range(6):                                   # a trip can stop on a text box: call it again, as the model would
        out = _grind(live)
        if live.r.detect_context() == GameContext.IN_BATTLE:
            break
    assert "while grinding" in out, out
    x, _y = live.r.read_player_pos()
    assert tuple(live.r.read_current_map()) == POCKET_MAP and x >= 43, (live.r.read_current_map(), live.r.read_player_pos(), out)


def test_a_heal_from_the_pocket_walks_to_the_plateaus_center_without_flying(live, monkeypatch):
    _on_the_plateau(live)
    monkeypatch.setattr(live.c, "_auto_fight", lambda: pytest.fail("fought for the model"))
    for _ in range(6):
        _grind(live)
        if live.r.detect_context() == GameContext.IN_BATTLE:
            break
    for _ in range(6):
        if live.r.detect_context() != GameContext.IN_BATTLE:
            break
        live.c._flee_battle()
    assert tuple(live.r.read_current_map()) == POCKET_MAP
    flights = []
    monkeypatch.setattr(live.c, "_fly_to", lambda town: flights.append(town) or "Can't fly in this test.")
    out = ""
    for _ in range(6):
        live.c._grind_run = live.c._grind_run or {"lvl": 45, "floor": 0, "focus": 0}
        out = live.c._heal(force=True)
        if tuple(live.r.read_current_map()) == PLATEAU_CENTER:
            break
        if live.r.detect_context() == GameContext.IN_BATTLE:
            live.c._flee_battle()
    assert tuple(live.r.read_current_map()) == PLATEAU_CENTER and not flights, (live.r.read_current_map(), flights, out)
