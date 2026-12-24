"""Reasoning never reaches history, whatever ENABLE_THINKING says (#374)."""
import types

import pytest

from agent.history import split_think

CASES = [
    ("<think>plan</think>\nGo north", "plan", "Go north"),
    ("no thinking here", "", "no thinking here"),
    ("<think>a</think>x<think>b</think>y", "a\nb", "xy"),
    ("<THINK>caps</THINK>ok", "caps", "ok"),
    ("<think>plan that got cut off by MAX_TOKENS", "plan that got cut off by MAX_TOKENS", ""),
    ("answer first <think>and then it started thinking and was cut", "and then it started thinking and was cut", "answer first"),
    ("implicit opening tag reasoning</think>the answer", "implicit opening tag reasoning", "the answer"),
    ("", "", ""),
]


@pytest.mark.parametrize("raw,thinking,answer", CASES)
def test_split_think(raw, thinking, answer):
    assert split_think(raw) == (thinking, answer)
    assert "<think" not in split_think(raw)[1].lower()


pytest.importorskip("openai")
import agent.lm_studio_client as lsc  # noqa: E402
from agent.lm_studio_client import AgentClient  # noqa: E402


def _msg(content, **extra):
    return types.SimpleNamespace(content=content, model_extra=extra, tool_calls=None)


@pytest.mark.parametrize("flag", [False, True])
@pytest.mark.parametrize("raw,thinking,answer", CASES)
def test_the_stored_content_never_contains_reasoning(monkeypatch, flag, raw, thinking, answer):
    monkeypatch.setattr(lsc, "ENABLE_THINKING", flag)
    shown, stored = AgentClient.__new__(AgentClient)._extract_response(_msg(raw))
    assert stored == answer and "<think" not in stored.lower()
    assert shown == thinking                                        # always returned: the run log keeps it; step() decides what is shown


@pytest.mark.parametrize("field", ["reasoning_content", "reasoning"])
def test_separate_reasoning_fields_are_returned_but_not_stored(field):
    shown, stored = AgentClient.__new__(AgentClient)._extract_response(_msg("Go north", **{field: " deep thought "}))
    assert (shown, stored) == ("deep thought", "Go north")


def _stepper(msg, finish="stop"):
    """A client whose endpoint always answers `msg`."""
    reply = types.SimpleNamespace(choices=[types.SimpleNamespace(message=msg, finish_reason=finish)], usage=types.SimpleNamespace(prompt_tokens=10, completion_tokens=4096))
    c = AgentClient.__new__(AgentClient)
    c.llm, c.llm_calls = types.SimpleNamespace(chat=types.SimpleNamespace(completions=types.SimpleNamespace(create=lambda **kw: reply))), 0
    c.total_prompt_tokens = c.total_completion_tokens = c.total_cached_tokens = 0
    c.messages = [{"role": "system", "content": "s"}]
    return c


@pytest.mark.parametrize("flag,shown", [(True, "Diglett is weak to Water"), (False, "Go north")])
def test_the_run_log_gets_the_reasoning_even_when_it_is_not_shown(monkeypatch, flag, shown):
    """1,108 model calls in two reviewed runs left an empty `reasoning`: nobody could tell why the model did what it did."""
    monkeypatch.setattr(lsc, "ENABLE_THINKING", flag)
    c, rows = _stepper(_msg("Go north", reasoning="Diglett is weak to Water")), []
    c.run_log = types.SimpleNamespace(event=lambda kind, **kw: rows.append((kind, kw)))
    text, _actions = c.step("obs")
    assert [kw["reasoning"] for kind, kw in rows if kind == "llm"] == ["Diglett is weak to Water"]
    assert text == shown and "Diglett" not in c.messages[-1]["content"]


def test_a_reply_cut_off_inside_its_reasoning_leaves_a_well_formed_turn():
    c = _stepper(_msg("<think>and then I wondered about"), finish="length")
    c.step("obs")
    last = c.messages[-1]
    assert last["role"] == "assistant" and "<think" not in last["content"] and "cut off" in last["content"]
