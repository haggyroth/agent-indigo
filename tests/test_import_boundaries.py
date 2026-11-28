"""CLAUDE.md's module boundaries as a test (#475): the rules used to be prose, and `memory/` imported the agent layer and `knowledge/` imported `memory/` unnoticed.

Every import is checked, including the lazy ones inside functions; imports under `if TYPE_CHECKING:` are annotations only and do not count."""
import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# directory (or file) -> top-level packages it must NOT import
RULES = {
    "game": {"agent", "memory", "evals", "main", "openai"},                    # drives the emulator and decodes memory: no LLM, no scoring, no persistence
    "knowledge": {"agent", "memory", "evals", "main", "openai"},               # pure data and string construction
    "memory": {"agent", "evals", "main", "openai"},                            # reads / writes memory structures only
    "evals/goals.py": {"agent", "main", "openai", "rich"},                     # the goal predicates and scenarios stay light-importing (CI-testable)
    "evals/scenarios.py": {"agent", "main", "openai", "rich"},
}


def _is_type_checking(test) -> bool:
    return (isinstance(test, ast.Name) and test.id == "TYPE_CHECKING") or (isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING")


def _imports(tree):
    """(top-level package, line) for every import that is not guarded by TYPE_CHECKING."""
    def walk(node):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.If) and _is_type_checking(child.test):
                for other in child.orelse:
                    yield from walk_one(other)
                continue
            yield from walk_one(child)

    def walk_one(node):
        if isinstance(node, ast.Import):
            for a in node.names:
                yield a.name.split(".")[0], node.lineno
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            yield node.module.split(".")[0], node.lineno
        yield from walk(node)
    yield from walk(tree)


def _violations():
    out = []
    for target, forbidden in RULES.items():
        path = ROOT / target
        for f in ([path] if path.is_file() else sorted(path.rglob("*.py"))):
            for pkg, line in _imports(ast.parse(f.read_text())):
                if pkg in forbidden:
                    out.append(f"{f.relative_to(ROOT)}:{line} imports {pkg}")
    return out


def test_the_module_boundaries_hold():
    assert _violations() == []


def test_the_checker_sees_lazy_imports_and_ignores_type_checking_ones():
    src = "import os\ndef f():\n    from agent.skills.hm import X\nif TYPE_CHECKING:\n    from memory.long_term import L\n"
    assert [p for p, _ in _imports(ast.parse(src))] == ["os", "agent"]
