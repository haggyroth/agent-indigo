"""use_move's HP summary waits for the whole turn: the controller func reads a stale CHOOSE_ACTION right after our move commits, so when we
outspeed the foe the summary used to report our HP from before its reply."""
import pytest

pytest.importorskip("openai")

from agent.lm_studio_client import AgentClient   # noqa: E402
from game.constants import Addr                    # noqa: E402
from game.state import GameContext, PokemonStatus  # noqa: E402


class _Turn:
    """A turn that plays for `frames` frames; the foe's reply lands just before the end."""
    def __init__(self, frames=480, hp_after=161, foe_hp=100, context_after=None):
        self.t = 0
        self.frames, self.hp_after, self.foe_hp, self.context_after = frames, hp_after, foe_hp, context_after

    def detect_context(self):
        if self.context_after is not None and self.t >= self.frames:
            return self.context_after
        return GameContext.IN_BATTLE

    def read32(self, addr):
        if addr == Addr.BATTLE_CTRL_FUNC:
            return Addr.CTRL_CHOOSE_ACTION           # stale for the whole turn
        if addr == Addr.BATTLE_MAIN_FUNC:
            return Addr.BATTLE_MAIN_ACTION_SELECT if self.t >= self.frames else 0x080155C9
        return 0

    def read16(self, addr):
        return 187 if addr == Addr.BATTLE_MON0_SPECIES + 0x2C else 0

    def read_active_battle_hp(self):
        return self.hp_after if self.t >= self.frames - 30 else 187

    def read_active_battle_species(self):
        return 18

    def read_party(self):
        return []

    def read_enemy_lead(self):
        return PokemonStatus(slot=0, level=50, current_hp=self.foe_hp, max_hp=118, status="healthy", species_id=95, species_name="Onix")

    def tick(self, n=1):
        self.t += n


def _client(fake):
    c = AgentClient.__new__(AgentClient)
    c.reader = fake
    c.mgba = fake
    c._battle_settle = lambda: "settled"
    return c


def test_summary_has_our_hp_after_the_foes_reply():
    fake = _Turn()
    assert "yours 161/187" in _client(fake)._turn_summary()


def test_no_waiting_when_the_game_already_wants_our_choice():
    fake = _Turn(frames=0)
    _client(fake)._await_turn_end()
    assert fake.t == 0


def test_a_faint_hands_over_without_waiting_out_the_timeout():
    fake = _Turn(frames=10_000, foe_hp=0)
    _client(fake)._await_turn_end()
    assert fake.t < 300


def test_leaving_the_battle_ends_the_wait():
    fake = _Turn(frames=120, context_after=GameContext.OVERWORLD)
    _client(fake)._await_turn_end()
    assert 120 <= fake.t < 150


def test_the_wait_is_bounded():
    fake = _Turn(frames=1_000_000)
    _client(fake)._await_turn_end()
    assert fake.t <= 1500
