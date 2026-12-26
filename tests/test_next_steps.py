"""The call a cut-short trip names, and a battle press that comes too late: no emulator."""
import pytest

from agent.skills.base import NO_RESUME, call_text
from game.constants import Addr


@pytest.mark.parametrize("name,args,text", [
    ("shop", {}, "shop()"),
    ("shop", {"item": "Max Potion", "quantity": 3}, "shop(item='Max Potion', quantity=3)"),
    ("shop", {"sell": True, "item": ""}, "shop(sell=true)"),
    ("daycare", {"action": "deposit", "pokemon": "Farfetch'd"}, "daycare(action='deposit', pokemon=\"Farfetch'd\")"),
])
def test_a_call_is_written_as_the_model_writes_it(name, args, text):
    assert call_text(name, args) == text


def _client():
    from agent.lm_studio_client import AgentClient
    return AgentClient.__new__(AgentClient)


def test_a_trip_inside_a_tool_resumes_that_tool_and_go_to_resumes_itself(monkeypatch):
    c, seen = _client(), []
    monkeypatch.setattr(type(c), "_cross_water", lambda self, d, mode, auto, call: seen.append(call) or "stopped")
    c.reader = type("R", (), {"read_current_map": lambda self: (3, 0)})()
    for tool, want in ((call_text("shop", {"item": "Repel"}), "shop(item='Repel')"), ("", None)):
        c._tool_call = tool
        c._go_to("Pewter City")
        assert seen[-1] == want
    c._tool_call = "shop()"
    c._go_to("Pewter City", resume_call="quest('cut')")
    assert seen[-1] == "quest('cut')", "a quest's own call wins"
    assert "go_to" in NO_RESUME


def test_the_trip_log_and_go_to_name_the_place_not_its_number(monkeypatch):
    from agent import events
    c, said = _client(), []
    monkeypatch.setattr(type(c), "_cross_water", lambda self, *a: self._stop("battle", "stopped"))
    monkeypatch.setattr(events, "emit", lambda kind, text, **kw: said.append((kind, text, kw.get("target"))))
    c.reader = type("R", (), {"read_current_map": lambda self: (3, 0)})()
    c._go_to("map:3,35")
    c._go_to("map:3,22,0")
    assert said == [("trip", "trip to Route 17 (Cycling Road) ended: battle", "Route 17 (Cycling Road)"),
                    ("trip", "trip to Route 4 (the part around (58,9)) ended: battle", "Route 4 (the part around (58,9))")]


def test_every_named_address_leads_back_to_its_map():
    """_dest_name's answer is what the model is told to call go_to with (harbours included)."""
    from knowledge.ferry import HARBORS
    from knowledge.map_graph import MAP_KIND
    c = _client()
    c.reader = type("R", (), {"read_current_map": lambda self: (3, 0), "read_player_pos": lambda self: (10, 10), "read_flag": lambda self, n: True})()
    lost = []
    for mp in [*HARBORS.values(), *(m for m, k in MAP_KIND.items() if k in ("pokecenter", "mart"))]:
        name = c._dest_name(f"map:{mp[0]},{mp[1]}")
        if tuple(c._resolve_destination(name)[0] or ())[:2] != tuple(mp):
            lost.append((mp, name, c._resolve_destination(name)))
    assert not lost


class _Pad:
    def __init__(self, after):
        self.screen, self.after, self.held = Addr.CB2_BATTLE, after, []

    def read32(self, addr):
        return self.screen if addr == Addr.GMAIN_CALLBACK2 else 0

    def wait_until_idle(self, *a, **k):
        self.screen = self.after

    def hold(self, button, frames):
        self.held.append(button)


@pytest.mark.parametrize("after,pressed", [(Addr.CB2_BATTLE, True), (Addr.CB2_OVERWORLD, False), (Addr.CB2_MAP_LOAD, False)])
def test_a_battle_press_is_dropped_once_the_battle_screen_is_gone(after, pressed):
    c = _client()
    c.mgba = _Pad(after)
    assert c._battle_press("A") is pressed
    assert c.mgba.held == (["A"] if pressed else [])


def test_the_way_back_to_the_field_is_a_load_screen_not_a_menu():
    """The callback between a battle and the field, with MENU_OPEN left over from an earlier menu."""
    from game.memory_reader import LeafGreenReader
    from game.state import GameContext

    class M:
        def read32(self, a):
            return 0x08056809 if a == Addr.GMAIN_CALLBACK2 else 0

        def read8(self, a):
            return 1 if a == Addr.MENU_OPEN else 0

        read16 = read8
    r = LeafGreenReader.__new__(LeafGreenReader)
    r.client = M()
    assert r.detect_context() == GameContext.TRANSITIONING
