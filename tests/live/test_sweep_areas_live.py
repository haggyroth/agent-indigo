"""quest('sweep <area>') through the hard areas on the real game: card-key doors and pads, the statue switch, boulders, the lift, the Cycling Road's gate and Cut pocket, the S.S. Anne's cabin doors, Mt. Ember's rocks and boulders, the ferry between islands.
Every other pre-League area is checked by tools/check_area_sweeps.py (too long for every run of the suite). Staging: live/sweep_stage.py."""
import pytest

from live import sweep_stage

pytestmark = pytest.mark.filterwarnings("ignore::DeprecationWarning")


@pytest.mark.parametrize("area", ["Silph Co.", "Pokémon Mansion", "Rocket Hideout", "Victory Road",
                                  "Routes 16-18, Celadon (Cycling Road)", "S.S. Anne",
                                  "Kindle Road / Mt. Ember", "Two-Three Island (Cape Brink, Bond Bridge, Berry Forest)"])
def test_sweep_clears_the_area(live, area):
    sweep_stage.stage(live, area)
    trainers, items, out = sweep_stage.clear(live, area)
    assert not trainers and not items, (trainers, items, out)
