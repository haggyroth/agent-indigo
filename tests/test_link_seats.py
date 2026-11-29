"""enter_trade_room walks each core to its seat from where it REALLY stands (live-suite flake: the slave ended one tile past its seat, at (8,5) instead of (7,5), and the trade screen never came
up). No emulator: a fake Trade Center."""
import pytest

from game import link
from game.link import DOWN, LEFT, RIGHT, UP

DELTA = {UP: (0, -1), DOWN: (0, 1), LEFT: (-1, 0), RIGHT: (1, 0)}


class Core:
    def __init__(self, world, i):
        self.world, self.i = world, i

    def read32(self, addr):
        return link.CB2_TRADE_SCREEN if self.world.linked else link.CB2_OVERWORLD


class Room:
    """Two players in a small room: walls around, a free entrance column and approach row. The link starts once both stand on their seats and 60 frames pass."""
    def __init__(self, starts):
        self.pos = [tuple(s) for s in starts]
        self.clients = [Core(self, 0), Core(self, 1)]
        self.history, self.seated_frames, self.linked, self.presses = [], 0, False, 0

    def maps(self):
        return [link.TRADE_CENTER, link.TRADE_CENTER]

    def positions(self):
        return list(self.pos)

    def press(self, k0=0, k1=0, hold=6, rest=24, timeout_ms=0):
        self.presses += 1
        for i, k in enumerate((k0, k1)):
            if k in DELTA:
                dx, dy = DELTA[k]
                nx, ny = self.pos[i][0] + dx, self.pos[i][1] + dy
                if 1 <= nx <= 10 and 1 <= ny <= 10:                  # the room's walls
                    self.pos[i] = (nx, ny)
        self._tick(hold + rest)

    def run(self, frames, timeout_ms=0):
        self._tick(frames)

    def _tick(self, frames):
        if tuple(self.pos[0]) == link.SEATS[0] and tuple(self.pos[1]) == link.SEATS[1]:
            self.seated_frames += frames
            if self.seated_frames >= 60:
                self.linked = True
        else:
            self.seated_frames = 0


@pytest.mark.parametrize("starts", [
    ((5, 9), (6, 9)),          # the usual
    ((5, 9), (7, 9)),          # the slave one tile further right: the old script sent it to (8,5)
    ((4, 9), (6, 9)),
    ((6, 8), (5, 9)),          # the cores swapped sides of the column
    ((5, 7), (8, 8)),          # one already near the approach row
    ((8, 5), (8, 5)),          # both on the seat row, past the seats
])
def test_each_core_reaches_its_own_seat_from_wherever_it_starts(starts):
    room = Room(starts)
    link.enter_trade_room(room)
    assert room.pos == [link.SEATS[0], link.SEATS[1]] and room.linked


def test_the_seat_key_takes_one_step_toward_the_seat_by_the_route_the_old_script_used():
    seat = (7, 5)
    assert link._seat_key((6, 9), seat) == UP                  # out of the entrance column
    assert link._seat_key((6, 6), seat) == RIGHT               # along the approach row
    assert link._seat_key((7, 6), seat) == UP                  # under the seat: onto it
    assert link._seat_key((8, 5), seat) == LEFT                # the overshoot that failed a live run: back along the seat row
    assert link._seat_key((7, 4), seat) == DOWN
    assert link._seat_key((7, 5), seat) == 0 and link._seat_key(None, seat) == 0


def test_a_room_it_cannot_reach_the_seats_in_fails_with_the_positions(tmp_path, monkeypatch):
    monkeypatch.setattr(link, "FAILURE_DIR", tmp_path)
    room = Room(((5, 9), (6, 9)))
    room.clients[0].save_state_file = room.clients[1].save_state_file = lambda p: None
    room.clients[0].framebuffer_png = room.clients[1].framebuffer_png = lambda: b""
    room.frame_counters = lambda: [0, 0]
    room.sio_modes = lambda: [2, 2]
    room.press = lambda *a, **k: None                          # the keys do nothing
    with pytest.raises(link.LinkError, match="trade screen never came up .*positions"):
        link.enter_trade_room(room)
