"""Tool-execution loop must never orphan tool_calls in history (#61).

The assistant message carrying `tool_calls` is appended to history before tools
run. If a tool raises (malformed/truncated args) and we bail, that message is
left without its matching `role:"tool"` responses, and every subsequent Chat
Completions request 400s. This locks in: a raising _execute still yields exactly
one tool response per tool_call, and malformed JSON args don't crash the loop.

Needs the openai SDK (AgentClient imports it); skipped in the dependency-light
CI job, same as the binding/ROM tests.
"""
import types
import pytest

pytest.importorskip("openai")

from agent.lm_studio_client import AgentClient  # noqa: E402


# ── Minimal fakes ─────────────────────────────────────────────────────────────

def _tool_call(call_id: str, name: str, arguments: str):
    fn = types.SimpleNamespace(name=name, arguments=arguments)
    return types.SimpleNamespace(
        id=call_id, function=fn,
        model_dump=lambda: {"id": call_id, "type": "function",
                            "function": {"name": name, "arguments": arguments}},
    )


class _FakeCompletions:
    """Returns queued responses in order; each is a list of tool_calls (or None).
    Every response reports usage (prompt=10, completion=5) so spend tracking has
    something to accumulate."""
    def __init__(self, scripted):
        self._scripted = list(scripted)

    def create(self, **kwargs):
        tool_calls = self._scripted.pop(0) if self._scripted else None
        msg = types.SimpleNamespace(content="", tool_calls=tool_calls, model_extra={})
        choice = types.SimpleNamespace(message=msg)
        usage = types.SimpleNamespace(prompt_tokens=10, completion_tokens=5)
        return types.SimpleNamespace(choices=[choice], usage=usage)


def _make_client(scripted) -> AgentClient:
    client = AgentClient.__new__(AgentClient)   # bypass __init__ (no OpenAI/network)
    client.llm = types.SimpleNamespace(
        chat=types.SimpleNamespace(completions=_FakeCompletions(scripted)))
    client.messages = [{"role": "system", "content": "sys"}]
    client._current_opponent = ""
    client.llm_calls = 0
    client.total_prompt_tokens = 0
    client.total_completion_tokens = 0
    client.total_cached_tokens = 0
    return client


# ── Tests ─────────────────────────────────────────────────────────────────────

def test_raising_execute_still_appends_one_tool_response(monkeypatch):
    # Round 1: one tool call that will blow up. Round 2: no tool calls (terminate).
    tc = _tool_call("call_1", "walk_to", '{"x": 5, "y": 3}')
    client = _make_client([[tc], None])
    monkeypatch.setattr(client, "_execute",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))

    reasoning, actions = client.step("obs")

    tool_msgs = [m for m in client.messages if m["role"] == "tool"]
    assert len(tool_msgs) == 1
    assert tool_msgs[0]["tool_call_id"] == "call_1"
    assert "failed" in tool_msgs[0]["content"].lower()
    # And the assistant tool_calls message that preceded it is present (not orphaned).
    assert any(m["role"] == "assistant" and m.get("tool_calls") for m in client.messages)


def test_malformed_json_args_do_not_crash_action_logging(monkeypatch):
    # Truncated JSON in a press_button call — _execute succeeds (fake), but the
    # action-logging json.loads must not raise on the bad args.
    tc = _tool_call("call_2", "press_button", '{"button": "A"')  # missing closing brace
    client = _make_client([[tc], None])
    monkeypatch.setattr(client, "_execute", lambda *a, **k: "ok")

    reasoning, actions = client.step("obs")   # must not raise

    tool_msgs = [m for m in client.messages if m["role"] == "tool"]
    assert len(tool_msgs) == 1
    # press_button action is still recorded (button unknown → '?')
    assert actions == ["press:?"]


@pytest.mark.parametrize("sent,replayed", [
    ('{"button": "A"', "{}"),                                  # cut off by MAX_TOKENS
    ("", "{}"), ('{"button": NaN}', "{}"),
    ('"A"', '{"button": "A"}'),                                # a bare value is repaired for the tool, so the history shows the repaired call
    ('{ "button":"A" }', '{ "button":"A" }'),                  # fine as it is: not touched
])
def test_the_history_only_ever_carries_arguments_that_are_a_json_object(monkeypatch, sent, replayed):
    """Some servers parse the arguments of earlier calls: one broken call made every later request a 400."""
    client = _make_client([[_tool_call("c", "press_button", sent)], None])
    monkeypatch.setattr(client, "_execute", lambda *a, **k: "ok")
    client.step("obs")
    call = next(m for m in client.messages if m.get("tool_calls"))["tool_calls"][0]
    assert call["function"] == {"name": "press_button", "arguments": replayed} and call["id"] == "c"


def test_the_model_is_told_what_was_wrong_with_a_broken_call():
    client = _make_client([[_tool_call("c", "walk_to", '{"x": 5, "y"')], None])
    client._refused_by_rules = lambda name: ""
    client._execute = client._execute_inner
    client.step("obs")
    said = next(m for m in client.messages if m["role"] == "tool")["content"]
    assert "not valid JSON" in said and "nothing was done" in said and '{"x": 5, "y"' in said


def test_a_bare_value_does_not_leave_the_next_call_unanswered(monkeypatch):
    calls = [_tool_call("a", "press_button", '"A"'), _tool_call("b", "press_button", '{"button": "B"}')]
    client = _make_client([calls, None])
    monkeypatch.setattr(client, "_execute", lambda *a, **k: "ok")
    _, actions = client.step("obs")                              # raised AttributeError after the first answer
    assert [m["tool_call_id"] for m in client.messages if m["role"] == "tool"] == ["a", "b"]
    assert actions == ["press:A", "press:B"]


def test_every_tool_call_gets_a_response(monkeypatch):
    # Two tool calls in one round, the first raises — BOTH must get a response so
    # the tool_calls group is complete.
    tcs = [_tool_call("a", "walk_to", "{}"), _tool_call("b", "read_game_state", "{}")]
    client = _make_client([tcs, None])

    def flaky(name, _args):
        if name == "walk_to":
            raise ValueError("nope")
        return "state"
    monkeypatch.setattr(client, "_execute", flaky)

    client.step("obs")

    ids = [m["tool_call_id"] for m in client.messages if m["role"] == "tool"]
    assert ids == ["a", "b"]


def test_usage_is_accumulated_across_calls(monkeypatch):
    # Round 1 (tool call) + round 2 (terminate) = 2 API calls → 2×(10+5) tokens.
    tc = _tool_call("call_1", "read_game_state", "{}")
    client = _make_client([[tc], None])
    monkeypatch.setattr(client, "_execute", lambda *a, **k: "state")

    client.step("obs")

    assert client.llm_calls == 2
    assert client.total_prompt_tokens == 20
    assert client.total_completion_tokens == 10
    assert client.total_tokens == 30


def test_step_survives_missing_usage(monkeypatch):
    # Some endpoints omit usage — step must not crash, call count still exact.
    client = _make_client([None])
    monkeypatch.setattr(_FakeCompletions, "create",
                        lambda self, **k: types.SimpleNamespace(
                            choices=[types.SimpleNamespace(
                                message=types.SimpleNamespace(
                                    content="", tool_calls=None, model_extra={}))]))
    client.step("obs")
    assert client.llm_calls == 1
    assert client.total_tokens == 0


# ── Save/load state must report truthfully to the model (#63) ─────────────────

class _FakeMgba:
    def __init__(self, save_ok=True, load_ok=True):
        self._save_ok, self._load_ok = save_ok, load_ok
    def save_state(self, slot=0):
        return self._save_ok
    def load_state(self, slot=0):
        return self._load_ok


def _client_with_mgba(mgba) -> AgentClient:
    client = AgentClient.__new__(AgentClient)
    client.mgba = mgba
    return client


def test_load_state_failure_is_reported_not_masked():
    client = _client_with_mgba(_FakeMgba(load_ok=False))
    msg = client._execute("load_state", '{"slot": 0}')
    assert "FAILED" in msg


def test_load_state_success_is_reported():
    client = _client_with_mgba(_FakeMgba(load_ok=True))
    msg = client._execute("load_state", '{"slot": 0}')
    assert "loaded" in msg.lower() and "FAILED" not in msg


def test_save_state_failure_is_reported():
    client = _client_with_mgba(_FakeMgba(save_ok=False))
    msg = client._execute("save_state", '{"slot": 2}')
    assert "FAILED" in msg and "2" in msg


def test_calls_after_one_that_starts_a_battle_are_answered_not_run(monkeypatch):
    """go_to + walk_to in one message: the go_to meets a wild Pokémon, so the walk_to must not run on the old picture of the screen —
    but it still gets its tool response, or every later request would 400 on an unanswered tool_call."""
    from game.state import GameContext
    first, second = _tool_call("c1", "go_to", '{"destination": "Pewter City"}'), _tool_call("c2", "walk_to", '{"x": 5, "y": 3}')
    client = _make_client([[first, second], None])
    ctx = {"now": GameContext.OVERWORLD}
    client.reader = types.SimpleNamespace(detect_context=lambda: ctx["now"])
    ran = []

    def fake_execute(name, args):
        ran.append(name)
        ctx["now"] = GameContext.IN_BATTLE                 # the go_to ends on an encounter
        return "A wild Pidgey appeared!"
    monkeypatch.setattr(client, "_execute", fake_execute)

    _, actions = client.step("obs")

    assert ran == ["go_to"]
    assert actions == ["go_to"]
    tool_msgs = [m for m in client.messages if m["role"] == "tool"]
    assert [m["tool_call_id"] for m in tool_msgs] == ["c1", "c2"]
    assert tool_msgs[1]["content"].startswith("Not run:") and "go_to ended in a battle" in tool_msgs[1]["content"]


def test_calls_after_one_made_in_battle_still_run(monkeypatch):
    """Only a battle that STARTS during the message cancels the rest: two presses inside a fight are both the model's intent."""
    from game.state import GameContext
    calls = [_tool_call("c1", "press_button", '{"button": "A"}'), _tool_call("c2", "press_button", '{"button": "A"}')]
    client = _make_client([calls, None])
    client.reader = types.SimpleNamespace(detect_context=lambda: GameContext.IN_BATTLE)
    ran = []
    monkeypatch.setattr(client, "_execute", lambda name, args: ran.append(name) or "ok")

    client.step("obs")

    assert ran == ["press_button", "press_button"]
