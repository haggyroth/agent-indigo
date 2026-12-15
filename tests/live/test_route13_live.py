"""Route 13's walk west must not detour to a far shore to Surf because an NPC stands in the corridor to the first edge tile it tries."""
from game.state import GameContext

ROUTE_13 = (3, 31)


def test_walk_west_along_route_13_never_doubles_back(live, monkeypatch):
    import knowledge.flight as flight
    monkeypatch.setattr(flight, "best_flight", lambda *a, **k: None)          # walk, as a run without Fly does
    live.load("post_hof_played")
    live.fly_to("lavender town")
    xs, orig = [], live.m.run_frames

    def spy(n):
        orig(n)
        if tuple(live.r.read_current_map()) == ROUTE_13:
            xs.append(live.r.read_player_pos()[0])
    live.m.run_frames = spy
    try:
        for _ in range(40):
            out = live.c._go_to_tool("Fuchsia City", force=True, auto_trainers=True)
            if out.startswith("Arrived"):
                break
            if out.startswith("A wild") or live.r.detect_context() == GameContext.IN_BATTLE:
                live.c._flee_battle()
    finally:
        live.m.run_frames = orig
    assert out.startswith("Arrived"), out
    assert xs, "the walk never crossed Route 13"
    walked = sum(abs(b - a) for a, b in zip(xs, xs[1:]))
    assert walked <= (xs[0] - xs[-1]) + 40, f"walked {walked} columns for a {xs[0] - xs[-1]}-column crossing: it doubled back (the detour to a far shore)"
