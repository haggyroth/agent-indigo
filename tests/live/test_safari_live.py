"""quest('safari <species>') on the real game (#362): pay at the gate, walk to the species' area and stop at the first wild Pokémon, handing the Safari menu to the model."""
import json

from game.constants import Addr
from game.state import GameContext


def test_quest_safari_enters_walks_to_the_area_and_stops_at_a_wild_pokemon(live):
    live.load("vermilion")
    live.fly_to("Fuchsia City")
    live.set_money(2000)
    c = live.c
    assert "Safari Zone grass:" in c._execute("quest", json.dumps({"name": "safari"}))
    out = ""
    for _ in range(8):
        out = c._execute("quest", json.dumps({"name": "safari chansey", "auto_trainers": False}))
        if c._in_safari_battle():
            break
    assert c._in_safari_battle(), out
    assert "Safari Balls" in out and "safari('ball'" in out, out
    assert live.r.read_money() == 1500                           # the ¥500 entry fee, once
    assert tuple(live.r.read_current_map())[0] == 1 and tuple(live.r.read_current_map())[1] in (63, 64, 65, 66)
    # the model's move: run — and the next call carries on from inside (no second fee)
    c._execute("safari", json.dumps({"action": "run"}))
    out2 = c._execute("quest", json.dumps({"name": "safari chansey", "auto_trainers": False}))
    assert live.r.read_money() == 1500, out2


def _encounter(live) -> str:
    out = ""
    for _ in range(8):
        if live.c._in_safari_battle():
            break
        out = live.c._execute("quest", json.dumps({"name": "safari chansey"}))
    assert live.c._in_safari_battle(), out
    return out


def test_a_safari_throw_spends_one_ball_and_a_catch_takes_the_nickname(live):
    """A watched run reported "It broke free!" while "Gotcha!" was still on screen (a text controller was read as the Safari menu), then sat on the naming screen."""
    live.load("post_hof_played")
    live.set_money(50000)
    c, caught = live.c, ""
    for _ in range(16):
        seen = _encounter(live)
        assert "#" not in seen, seen                                  # the species is read once the intro has filled it in
        balls = live.m.read8(Addr.SAFARI_BALLS)
        out = c._execute("safari", json.dumps({"action": "ball", "nickname": "Probey"}))
        assert live.m.read8(Addr.SAFARI_BALLS) == balls - 1, out
        if "Gotcha" in out:
            caught = out
            break
        assert "It broke free" in out and ("got away" in out) != c._in_safari_battle(), out
    assert "Named it 'Probey'" in caught, caught
    assert "Probey" in [b["nickname"] for b in live.r.read_boxes()]     # the party is full
    assert live.r.detect_context() == GameContext.OVERWORLD


def test_running_out_of_safari_steps_ends_on_the_free_field(live):
    live.load("post_hof_played")
    live.set_money(50000)
    _encounter(live)
    live.c._execute("safari", json.dumps({"action": "run"}))
    live.m.write16(Addr.SAFARI_STEPS, 3)
    out = ""
    for _ in range(4):
        out = live.c._execute("quest", json.dumps({"name": "safari chansey"}))
        if "visit ended" in out:
            break
        if live.c._in_safari_battle():
            live.c._execute("safari", json.dumps({"action": "run"}))
    assert "visit ended" in out, out
    assert live.r.detect_context() == GameContext.OVERWORLD, out
