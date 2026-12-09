"""The dollar cost of a run (agent.pricing + the client + the end-of-run tally): computed from token counts, because no endpoint reports a price. No emulator, no network."""
from datetime import datetime, timezone
from types import SimpleNamespace as NS

import pytest

from agent import pricing

PEAK = datetime(2026, 12, 9, 14, 0, tzinfo=timezone.utc)         # a Wednesday, 14:00 UTC
OFF_PEAK = datetime(2026, 12, 9, 20, 0, tzinfo=timezone.utc)      # a Wednesday, 20:00 UTC
SATURDAY = datetime(2026, 12, 12, 14, 0, tzinfo=timezone.utc)


def test_the_peak_window_is_weekday_noon_to_six_utc():
    assert pricing.is_peak(PEAK) and not pricing.is_peak(OFF_PEAK) and not pricing.is_peak(SATURDAY)
    assert not pricing.is_peak(datetime(2026, 12, 9, 18, 0, tzinfo=timezone.utc)) and pricing.is_peak(datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc))


def test_cached_prompt_tokens_bill_at_the_cached_rate_and_the_off_peak_rate_halves_deepseek():
    rates, note = pricing.resolve("deepseek-v4.1-flash:1017-cloud", "http://localhost:11434/v1")
    assert rates is not None and not note
    # 1M prompt (400k cached) + 100k completion, at peak: 600k*0.30 + 400k*0.006 + 100k*1.20 per million
    assert pricing.call_cost(rates, 1_000_000, 100_000, 400_000, PEAK) == pytest.approx(0.18 + 0.0024 + 0.12)
    assert pricing.call_cost(rates, 1_000_000, 100_000, 400_000, OFF_PEAK) == pytest.approx(0.09 + 0.0012 + 0.06)
    assert pricing.call_cost(rates, 1_000_000, 100_000, 400_000, SATURDAY) == pytest.approx(0.09 + 0.0012 + 0.06)


def test_a_cached_count_larger_than_the_prompt_cannot_make_a_negative_cost():
    rates, _ = pricing.resolve("glm-5.3-flash:cloud")
    assert pricing.call_cost(rates, 100, 10, 500, PEAK) == pytest.approx(100 * 0.03 / 1e6 + 10 * 0.50 / 1e6)


def test_local_models_are_free_and_unknown_cloud_models_say_why_not():
    free, _ = pricing.resolve("qwen/qwen3-14b", "http://localhost:1234/v1")
    assert free is not None and free.source == "local" and pricing.call_cost(free, 10_000, 1_000, 0, PEAK) == 0
    none, why = pricing.resolve("gpt-4o", "https://api.openai.com/v1")
    assert none is None and "PRICE_INPUT_PER_M" in why
    unknown_cloud, why = pricing.resolve("somemodel:cloud", "http://localhost:11434/v1")
    assert unknown_cloud is None and why                                              # a localhost daemon relaying a cloud model is not free


def test_price_overrides_win_over_the_table_and_cached_defaults_to_input():
    r, _ = pricing.resolve("deepseek-v4.1-flash:cloud", "", 2.0, 8.0)
    assert (r.input, r.cached, r.output) == (2.0, 2.0, 8.0)
    r, _ = pricing.resolve("gpt-4o", "https://api.openai.com/v1", 2.5, 10.0, 1.25)
    assert (r.input, r.cached, r.output, r.source) == (2.5, 1.25, 10.0, "PRICE_* override")
    half, _ = pricing.resolve("gpt-4o", "https://api.openai.com/v1", 2.5, -1.0)         # one of the pair alone is not a price
    assert half is None


def test_money_keeps_cents_for_big_runs_and_four_decimals_for_small_ones():
    assert pricing.money(None) == "n/a" and pricing.money(0.0123456) == "$0.0123" and pricing.money(12.3456) == "$12.35"


def _client(model, base, usages):
    pytest.importorskip("openai")
    import config
    from agent.lm_studio_client import AgentClient

    class Completions:
        def create(self, **kw):
            return NS(choices=[NS(message=NS(content="ok", tool_calls=None, model_extra={}))], usage=usages.pop(0))

    c = AgentClient.__new__(AgentClient)
    c.llm = NS(chat=NS(completions=Completions()))
    c.messages = [{"role": "system", "content": "sys"}]
    c._current_opponent = ""
    c.llm_calls = c.total_prompt_tokens = c.total_completion_tokens = c.total_cached_tokens = 0
    c.events = []
    c.run_log = NS(event=lambda kind, **f: c.events.append((kind, f)), dir=None, t0=0)
    return c, (config.MODEL_NAME, config.LLM_BASE_URL)


def test_the_client_prices_every_call_and_logs_it(monkeypatch):
    import config
    monkeypatch.setattr(config, "MODEL_NAME", "glm-5.3-flash:cloud")
    monkeypatch.setattr(config, "LLM_BASE_URL", "http://localhost:11434/v1")
    c, _ = _client("", "", [NS(prompt_tokens=1_000_000, completion_tokens=100_000, prompt_tokens_details=NS(cached_tokens=500_000)),
                           NS(prompt_tokens=10, completion_tokens=1)])
    c.step("obs")
    c.step("obs")
    expected = (500_000 * 0.15 + 500_000 * 0.03 + 100_000 * 0.50 + 10 * 0.15 + 1 * 0.50) / 1e6
    assert c.cost_usd == pytest.approx(expected)
    llm = [f for k, f in c.events if k == "llm"]
    assert llm[0]["cost_usd"] == pytest.approx(0.075 + 0.015 + 0.05, rel=1e-3) and llm[1]["cost_usd"] > 0


def test_a_model_with_no_price_reports_none_not_zero(monkeypatch):
    import config
    monkeypatch.setattr(config, "MODEL_NAME", "gpt-4o")
    monkeypatch.setattr(config, "LLM_BASE_URL", "https://api.openai.com/v1")
    c, _ = _client("", "", [NS(prompt_tokens=1000, completion_tokens=10)])
    c.step("obs")
    assert c.cost_usd is None and "PRICE_INPUT_PER_M" in c.cost_note


def test_the_run_tally_and_the_episode_result_state_the_dollars(monkeypatch):
    import config
    from main import EpisodeResult, _cost_text, _run_summary
    monkeypatch.setattr(config, "MODEL_NAME", "deepseek-v4.1-flash:1017-cloud")
    monkeypatch.setattr(config, "LLM_BASE_URL", "http://localhost:11434/v1")
    c, _ = _client("", "", [NS(prompt_tokens=2_000_000, completion_tokens=200_000)])
    c.step("obs")
    assert _cost_text(c) in ("$0.8400", "$0.4200")                                     # peak or off-peak when the test runs
    assert "cost=$" in _run_summary(c, 5)
    r = EpisodeResult(reason="goal", passed=True, steps=1, llm_calls=2, prompt_tokens=1000, completion_tokens=10, final_map=(3, 0), final_pos=(1, 1), badges=0, cost_usd=1.5)
    assert "cost=$1.5000" in r.summary() and r.to_dict()["cost_usd"] == 1.5
    monkeypatch.setattr(config, "MODEL_NAME", "gpt-4o")
    monkeypatch.setattr(config, "LLM_BASE_URL", "https://api.openai.com/v1")
    c2, _ = _client("", "", [NS(prompt_tokens=10, completion_tokens=1)])
    c2.step("obs")
    assert _cost_text(c2).startswith("n/a (no price known for gpt-4o")


def test_a_free_local_endpoint_says_so(monkeypatch):
    import config
    from main import _cost_text
    monkeypatch.setattr(config, "MODEL_NAME", "qwen/qwen3-14b")
    monkeypatch.setattr(config, "LLM_BASE_URL", "http://localhost:1234/v1")
    c, _ = _client("", "", [NS(prompt_tokens=10_000, completion_tokens=100)])
    c.step("obs")
    assert _cost_text(c) == "$0.0000 (local)"
