"""quest('sweep <area>') through the hard areas on the real game: card-key doors and pads, the statue switch, boulders, the lift, the Cycling Road's gate and Cut pocket, the S.S. Anne's cabin doors, Mt. Ember's rocks and boulders, the ferry between islands,
Cerulean Cave's ladders, Icefall Cave's thin ice, the far islands' sea routes and the warehouse whose boss sends the Rockets away.
Every other area is checked by tools/check_area_sweeps.py (too long for every run of the suite). Staging: live/sweep_stage.py."""
import pytest

from live import sweep_stage

pytestmark = pytest.mark.filterwarnings("ignore::DeprecationWarning")


@pytest.mark.parametrize("area", ["Silph Co.", "Pokémon Mansion", "Rocket Hideout", "Victory Road",
                                  "Routes 16-18, Celadon (Cycling Road)", "S.S. Anne",
                                  "Kindle Road / Mt. Ember", "Two-Three Island (Cape Brink, Bond Bridge, Berry Forest)",
                                  "Four Island / Icefall Cave", "Five Island region", "Six Island region", "Seven Island region", "Cerulean Cave"])
def test_sweep_clears_the_area(live, area):
    sweep_stage.stage(live, area)
    trainers, items, out = sweep_stage.clear(live, area)
    assert not trainers and not items, (trainers, items, out)


def test_a_sweep_interrupted_up_the_summit_path_does_not_walk_back_out(live):
    """Wild battles end the call partway up Mt. Ember. The next call used to go_to the exterior (the Ultra Ball's map) and start the climb again, forever."""
    area = "Kindle Road / Mt. Ember"
    sweep_stage.stage(live, area)
    from knowledge.area_sweeps import AREAS
    for flag in (*AREAS[area]["trainers"], *AREAS[area]["items"]):
        live.set_flag(flag, flag != 493)                               # only the Ultra Ball on the upper ledge is left
    live.warp_to((1, 99), 10, 28)                                      # where a wild battle left the last call, on 2F
    maps, travel = [], live.c._go_to_map_tuple

    def recording(target, *args, **kwargs):
        maps.append(tuple(target))
        return travel(target, *args, **kwargs)
    live.c._go_to_map_tuple = recording
    for _ in range(8):
        live.repel()
        live.heal_hp()
        if live.r.read_flag(493):
            break
        out = live.c._quest_tool("sweep " + area)
    assert live.r.read_flag(493), out
    assert not maps, f"the sweep travelled to {maps} instead of climbing on"
