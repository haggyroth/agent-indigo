"""Press budgets: the button-press savings of the 2026-11-29 audit, pinned on the real ROM (game/press_trace.py; tools/trace_presses.py reproduces any of these by hand).

The budgets sit a little above what the fixed drivers cost TODAY (measured: a Vermilion shop 90 presses, a heal at the counter 12, a save 18), so they fail on a real regression — the Mart counter
walk was 32 pressed Ups, a heal was 28 presses, a save 24 — and not on noise."""
from game.constants import Addr
from game.press_trace import PressTracer, longest_run, summarize


def _hurt_party(live):
    for i in range(len(live.r.read_party())):
        live.m.write16(Addr.PARTY_DATA + 100 * i + 0x56, 1)


def test_a_mart_visit_walks_to_the_clerk_once_and_never_into_the_counter(live):
    live.load("vermilion")
    with PressTracer(live.m, live.r) as t:
        t.label = "shop"
        out = live.c._execute("shop", "{}")
    s = summarize(t.rows)
    assert out.startswith("Bought"), out
    assert longest_run(t.rows) <= 3, f"{longest_run(t.rows)} bumped presses in a row (the old counter walk was 32)"
    assert s["presses"] <= 115, s                                                  # measured 90 (was 160)


def test_a_heal_at_the_counter_is_about_a_dozen_presses(live):
    live.load("post_surge")
    _hurt_party(live)
    with PressTracer(live.m, live.r) as t:
        out = live.c._execute("heal", "{}")
    assert out.startswith("Healed"), out
    assert summarize(t.rows)["presses"] <= 18, summarize(t.rows)                   # measured 12 (was 28: Up + A on every iteration through the heal jingle)


def test_save_game_answers_its_prompts_without_probing(live):
    live.load("threemon")
    with PressTracer(live.m, live.r) as t:
        out = live.c._execute("save_game", "{}")
    s = summarize(t.rows)
    assert out.startswith("Saved the game"), out
    assert s["presses"] <= 22 and s["buttons"].get("Up", 0) == 0, s                # measured 18, no Up at all (was 24, four Down/Up probe pairs)


def test_the_clients_own_counters_match_the_trace(live):
    """The run log records press_count / frame_count per tool call: they must agree with the independent trace."""
    live.load("post_surge")
    _hurt_party(live)
    p0, f0 = live.m.press_count, live.m.frame_count
    with PressTracer(live.m, live.r) as t:
        live.c._execute("heal", "{}")
    assert live.m.press_count - p0 == len(t.rows) > 0
    assert live.m.frame_count - f0 >= t.frames > 0                                 # (idle waits run frames the tracer's run_frames hook does not see)
