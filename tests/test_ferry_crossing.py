"""go_to crosses the sea by ferry (agent/skills/ferry._cross_water): no road joins a Sevii island to Kanto."""
from agent.skills.ferry import FerryMixin
from game.state import GameContext

FIVE_ISLAND, CERULEAN = (3, 16), (3, 3)


class _Reader:
    def __init__(self, here):
        self.here = here

    def read_current_map(self):
        return self.here

    def detect_context(self):
        return GameContext.OVERWORLD


class _Client(FerryMixin):
    """The ferry itself is replaced: what is tested is when go_to takes it and what it hands back."""

    def __init__(self, here, dock_says=None, ferry_says="Sailed."):
        self.reader = _Reader(here)
        self.dock_says, self.ferry_says, self.sailed = dock_says, ferry_says, []
        self._trip = self._stop_reason = None

    def _resolve_destination(self, destination):
        return CERULEAN, "Cerulean City"

    def _dest_name(self, destination):
        return destination

    def _go_to_map_tuple(self, target, name, call, mode="yield", auto_trainers=False):
        if self.dock_says:                                    # an encounter on the way: go_to saved the DOCK as the trip
            self._trip = {"dest": name, "target": name, "call": call}
            self._stop_reason = "battle"
        return self.dock_says

    def _ferry(self, arg="", walk=None):
        self.sailed.append(arg)
        if (msg := walk((36, 2))):
            return msg
        if self.ferry_says.startswith("Sailed"):
            self.reader.here = (3, 5)
        return self.ferry_says


def _cross(c, destination="Cerulean City"):
    return c._cross_water(destination, "yield", False, None)


def test_a_trip_on_one_side_of_the_sea_takes_no_ferry():
    c = _Client((3, 2))
    assert _cross(c) is None and c.sailed == []


def test_a_trip_from_an_island_sails_to_vermilion_first():
    c = _Client(FIVE_ISLAND)
    assert _cross(c) is None and c.sailed == ["vermilion"] and c._stop_reason is None


def test_a_refused_ferry_reads_as_a_hard_stop():
    c = _Client(FIVE_ISLAND, ferry_says="The Seagallop needs a pass.")
    out = _cross(c)
    assert out.startswith("Can't get to Cerulean City") and "needs a pass" in out and c._stop_reason == "no_walk"


def test_an_encounter_on_the_way_to_the_dock_resumes_toward_the_destination():
    c = _Client(FIVE_ISLAND, dock_says="A wild battle started.")
    assert _cross(c) == "A wild battle started."
    assert c._trip == {"dest": "Cerulean City", "target": "Cerulean City", "call": None}


def test_each_island_town_is_a_destination_on_its_own_island():
    """go_to("Five Island") has to name that island's town, and that town has to be across the sea from Kanto."""
    from knowledge.ferry import NAMES, side_of
    from knowledge.navigation import MAP_NAMES
    towns = {name: mp for mp, name in MAP_NAMES.items() if mp[0] == 3}
    for island in range(1, 8):
        assert side_of(towns[NAMES[island]]) == island
