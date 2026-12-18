"""No method may be defined by two of AgentClient's mixins: Python keeps the first in the MRO and the other silently never runs.

`_party_cursor_to` was defined by PartyMixin (the overworld party screen) and by BattleMixin (the settle-then-press version written for the battle party screen after "switches to slot 2
'randomly' failed"). PartyMixin comes first, so the battle's switch_pokemon and use_item(target=…) ran the simple loop and the hardened one was dead code."""
import collections
import inspect


def test_no_method_is_defined_by_two_mixins():
    from agent.lm_studio_client import AgentClient
    owners = collections.defaultdict(list)
    for cls in AgentClient.__mro__:
        for name, value in vars(cls).items():
            if inspect.isfunction(value) and not (name.startswith("__") and name.endswith("__")):
                owners[name].append(cls.__name__)
    clashes = {name: who for name, who in owners.items() if len(who) > 1}
    assert not clashes, f"defined in more than one class of AgentClient's MRO (only the first ever runs): {clashes}"


def test_the_battle_switch_uses_the_battle_cursor_driver():
    from agent.lm_studio_client import AgentClient
    assert AgentClient._battle_party_cursor_to.__qualname__ == "BattleMixin._battle_party_cursor_to"
    assert AgentClient._party_cursor_to.__qualname__ == "PartyMixin._party_cursor_to"
