"""The installed packages meet the floors in requirements.txt / requirements-test.txt (#480).

CI resolves the latest versions on every run, while a developer's .venv only changes when they upgrade it — so the local suite could be run (and the live suite attested) on versions BELOW the floors
the project declares (openai 3.50 against >=3.57, pytest 9.1 against >=9.2). This test fails in that case and says how to fix it. Optional packages (pygame for the viewer, cffi and setuptools for the native binding) are only checked when they are installed — they are left out of the parametrization,
not skipped, because CI fails the run on any test skipped for a missing dependency (#467); every other requirement must be installed."""
import re
from importlib import metadata
from pathlib import Path

import pytest
from packaging.requirements import Requirement

ROOT = Path(__file__).resolve().parents[1]
FILES = ("requirements.txt", "requirements-test.txt")
OPTIONAL = {"pygame", "cffi", "setuptools"}


def declared() -> list[Requirement]:
    out = []
    for name in FILES:
        for line in (ROOT / name).read_text().splitlines():
            line = re.sub(r"\s+#.*$", "", line).strip()
            if line and not line.startswith(("#", "-")):
                out.append(Requirement(line))
    return out


def installed(req: Requirement) -> bool:
    try:
        metadata.version(req.name)
        return True
    except metadata.PackageNotFoundError:
        return False


def checked() -> list[Requirement]:
    return [r for r in declared() if r.name not in OPTIONAL or installed(r)]


def test_the_requirement_files_declare_something():
    assert {r.name for r in declared()} >= {"openai", "pytest", "ruff"}      # the parser really read them: an empty list would let the check below pass vacuously


@pytest.mark.parametrize("req", checked(), ids=lambda r: r.name)
def test_the_installed_version_meets_the_declared_floor(req):
    assert installed(req), f"{req.name} is required by {FILES} but not installed: python -m pip install -r requirements.txt -r requirements-test.txt"
    have = metadata.version(req.name)
    assert req.specifier.contains(have, prereleases=True), (
        f"{req.name} {have} is installed but {req} is declared — upgrade the environment: "
        f"python -m pip install -r requirements.txt -r requirements-test.txt --upgrade-strategy only-if-needed")
