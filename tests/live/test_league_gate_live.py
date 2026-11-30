"""The League's level wall guards the door, not the rooms (LEAGUE_LOSS_RULE=wall stranded a chain run in Lorelei's room)."""
import json


def test_inside_a_room_the_raised_bar_does_not_refuse_the_quest(live, monkeypatch):
    import config
    live.load("league_agatha")                                   # Agatha's room, mid-battle: sealed in
    c = live.c
    monkeypatch.setattr(config, "LEAGUE_LOSS_RULE", "wall")
    c.ltm.data["league_losses"] = 40                             # a bar no team reaches: 40 losses x 2 levels
    assert tuple(live.r.read_current_map()) == (1, 77)
    out = c._execute("quest", json.dumps({"name": "elite_four", "auto_trainers": False}))
    assert "Not ready" not in out, out
    assert "battle" in out.lower(), out                          # the driver ran (it says to finish the battle that is on)
