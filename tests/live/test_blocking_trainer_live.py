"""A trainer in the only way through (staged: the trainer, the talk and the battle are the game's; the grid walk_to plans on is narrowed to one lane through them)."""
import json

from game.constants import Addr
from game.pathfinding import find_path
from game.state import GameContext

TRAINER, STAND, GOAL = (62, 14), (63, 14), (61, 14)          # Route 8


def test_walk_to_hands_over_the_battle_with_a_trainer_in_the_only_way(live):
    """walk_to answered "No walkable path … the target may be blocked" with the trainer battle already on screen."""
    live.load("route8")
    c, tm = live.c, live.c.tilemap
    tm.refresh()
    grid, w, h = tm.passable_grid()
    at, npcs = tuple(live.r.read_player_pos()), c._npc_tiles()
    assert TRAINER in npcs
    lane, here = {at, TRAINER, GOAL}, at
    for mv in find_path(at, STAND, lambda x, y: grid[y][x] and (x, y) not in npcs and (x, y) != GOAL, w, h, ledge=tm.ledge_dir, edge_ok=c._edge_ok()):
        dx, dy = c._MOVE_DELTA[mv]
        here = (here[0] + dx, here[1] + dy)
        lane.add(here)
    before = [(p.current_hp, p.pp) for p in live.r.read_party()]
    real = tm.passable_grid
    tm.passable_grid = lambda *a, **k: (None, 0, 0) if k.get("levels") else ([[(x, y) in lane for x in range(w)] for y in range(h)], w, h)
    try:
        out = c._execute("walk_to", json.dumps({"x": GOAL[0], "y": GOAL[1]}))
    finally:
        tm.passable_grid = real
    assert live.r.detect_context() == GameContext.IN_BATTLE and live.m.read32(Addr.BATTLE_TYPE_FLAGS) & Addr.BATTLE_TYPE_TRAINER
    assert "TRAINER battle started" in out and "No walkable path" not in out, out
    foe = live.r.read_enemy_lead()
    assert foe.current_hp == foe.max_hp and [(p.current_hp, p.pp) for p in live.r.read_party()] == before         # nobody has moved: the first turn is the model's
