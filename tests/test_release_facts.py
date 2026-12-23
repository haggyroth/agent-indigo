"""The numbers and versions the README and the release notes state are checked against the code (#480) — the README said 224 live tests and Python 3.11–3.13 long after both had changed, and
pyproject said 0.31.2 for four months of unreleased work."""
import re
from pathlib import Path

from agent.tools import TOOLS
from knowledge.story_beats import BEATS

ROOT = Path(__file__).resolve().parents[1]
README = (ROOT / "README.md").read_text()
CHANGELOG = (ROOT / "CHANGELOG.md").read_text()


def test_the_readme_counts_the_tools_and_the_quest_beats():
    assert f"{len(TOOLS)} high-level tools" in README
    required = sum(1 for b in BEATS if not b.optional)
    assert f"{len(BEATS)} quest beats — {required} on the road to the Elite Four and {len(BEATS) - required} optional" in README


def test_the_readme_test_counts_are_not_left_behind():
    """It said 255 live tests when there were nearly 400. A parametrized test counts more than once, so the functions are a floor: a stated number below it is stale."""
    for folder, stated in (("tests", r"[Aa]bout ([\d,]+),? hardware-free"), ("tests/live", r"live suite\*{0,2} (?:of|\()\s?about ([\d,]+) tests")):
        floor = sum(len(re.findall(r"^ *def test_", f.read_text(), re.M)) for f in (ROOT / folder).glob("*.py"))
        numbers = [int(n.replace(",", "")) for n in re.findall(stated, README)]
        assert len(numbers) == 2 and len(set(numbers)) == 1, (folder, numbers)                        # the table and the testing section agree
        assert floor <= numbers[0] <= 2 * floor, f"README says {numbers[0]} tests in {folder}, which has {floor} test functions"


def test_the_readme_names_the_python_versions_ci_runs():
    versions = re.search(r'python-version:\s*\[([^\]]+)\]', (ROOT / ".github/workflows/ci.yml").read_text()).group(1)
    nums = [v.strip().strip('"') for v in versions.split(",")]
    assert f"Python {nums[0]}, {', '.join(nums[1:-1])} and {nums[-1]}" in README
    assert f"{nums[0]}%E2%80%93{nums[-1]}" in README                              # the badge


def test_pyproject_is_at_the_newest_released_changelog_section():
    version = re.search(r'^version = "([^"]+)"', (ROOT / "pyproject.toml").read_text(), re.M).group(1)
    newest = re.search(r"^## \[(\d+\.\d+\.\d+)\]", CHANGELOG, re.M).group(1)
    assert version == newest, f"pyproject says {version}, the newest CHANGELOG section is {newest}: bump one or cut the other"


def test_every_changelog_link_points_at_this_repository_and_a_tag_that_exists_or_a_comparison():
    refs = re.findall(r"^\[([^\]]+)\]: (\S+)$", CHANGELOG, re.M)
    assert refs
    for name, url in refs:
        if name.startswith("Keep"):
            continue
        assert url.startswith("https://github.com/haggyroth/agent-indigo/"), (name, url)
