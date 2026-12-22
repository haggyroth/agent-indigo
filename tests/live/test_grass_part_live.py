"""Route 5 on the real ROM: its grass is a fenced strip entered from the north, out of reach from the lane travel arrives on."""
from game.state import GameContext
from knowledge.map_graph import region_at

ROUTE_5 = (3, 23)


def test_grind_that_picks_route_5_goes_round_into_the_grass(live, monkeypatch):
    import knowledge.grind_routes as gr
    live.load("post_hof_played")
    live.repel()
    live.c._execute("fly_to", '{"town": "Vermilion"}')
    monkeypatch.setattr(gr, "best_grass", lambda *a, **k: (ROUTE_5, []))        # the watched run's choice, made from Route 6
    live.repel()
    assert live.c._relocate_to_grass()
    assert live.r.read_current_map() == ROUTE_5 and live.r.detect_context() == GameContext.OVERWORLD
    assert region_at(ROUTE_5, *live.r.read_player_pos()) == "1" and live.c._nearest_grass() is not None
