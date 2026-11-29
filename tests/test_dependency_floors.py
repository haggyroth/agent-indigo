"""The installed packages meet the floors in requirements.txt / requirements-test.txt (#480).

CI resolves the latest versions on every run, while a developer's .venv only changes when they upgrade it — so the local suite could be run (and the live suite attested) on versions BELOW the floors
the project declares (openai 3.50 against >=3.57, pytest 9.1 against >=9.2). This test fails in that case and says how to fix it. Packages that are not installed are skipped: pygame and cffi are optional
(the viewer, the native binding) and are not needed by the hardware-free suite."""
import re
from importlib import metadata
from pathlib import Path

import pytest
from packaging.requirements import Requirement

ROOT = Path(__file__).resolve().parents[1]
FILES = ("requirements.txt", "requirements-test.txt")


def declared() -> list[Requirement]:
    out = []
    for name in FILES:
        for line in (ROOT / name).read_text().splitlines():
            line = re.sub(r"\s+#.*$", "", line).strip()
            if line and not line.startswith(("#", "-")):
                out.append(Requirement(line))
    return out


def test_the_requirement_files_declare_something():
    assert {r.name for r in declared()} >= {"openai", "pytest", "ruff"}      # the parser really read them: an empty list would let the check below pass vacuously


@pytest.mark.parametrize("req", declared(), ids=lambda r: r.name)
def test_the_installed_version_meets_the_declared_floor(req):
    try:
        have = metadata.version(req.name)
    except metadata.PackageNotFoundError:
        pytest.skip(f"{req.name} is not installed (optional)")
    assert req.specifier.contains(have, prereleases=True), (
        f"{req.name} {have} is installed but {req} is declared — upgrade the environment: "
        f"python -m pip install -r requirements.txt -r requirements-test.txt --upgrade-strategy only-if-needed")
