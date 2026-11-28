"""Every generated knowledge/*.py is byte-identical to what its tools/gen_*.py emits from the decomp (#472).

`knowledge/map_graph.py` was documented as generated while carrying ~350 hand-written lines, so a regeneration would have deleted them and nothing noticed. The hand code now lives apart from
the generated tables, and this test regenerates EVERY generator and compares, so drift in either direction (a hand edit to a generated file, a generator that changed) fails.

It needs a pret/pokefirered checkout: POKEFIRERED=<path> (default ~/Projects/pokefirered). Without one it skips — unless REQUIRE_DECOMP=1 (the CI job that checks the decomp out sets it), when
a missing decomp is a failure, not a silent skip."""
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
# Generators that cannot run here: gen_ra_set reads the RetroAchievements web API with the owner's credentials; gen_tool_docs rewrites CLAUDE.md / docs from agent/tools.py (own test).
NOT_FROM_THE_DECOMP = {"gen_ra_set", "gen_tool_docs"}


def _generators() -> dict[str, str]:
    """{generator name: the knowledge file its docstring says it writes} for every tools/gen_*.py that redirects stdout into knowledge/."""
    out = {}
    for f in sorted((ROOT / "tools").glob("gen_*.py")):
        m = re.search(r">\s*(knowledge/[a-z_0-9]+\.py)", f.read_text())
        if f.stem not in NOT_FROM_THE_DECOMP and m:
            out[f.stem] = m.group(1)
    return out


def _decomp() -> Path | None:
    path = Path(os.path.expanduser(os.environ.get("POKEFIRERED", "~/Projects/pokefirered")))
    return path if (path / "data" / "maps" / "map_groups.json").is_file() else None


def test_every_decomp_generator_is_covered():
    """A new tools/gen_*.py must say which knowledge file it writes (`> knowledge/x.py`) or be listed as not decomp-driven, so it cannot escape this check."""
    uncovered = [f.stem for f in (ROOT / "tools").glob("gen_*.py") if f.stem not in NOT_FROM_THE_DECOMP and f.stem not in _generators()]
    assert uncovered == []
    assert len(_generators()) >= 30


@pytest.mark.parametrize("name,target", sorted(_generators().items()))
def test_the_generated_file_matches_its_generator(name, target):
    decomp = _decomp()
    if decomp is None:
        if os.environ.get("REQUIRE_DECOMP") == "1":
            pytest.fail("REQUIRE_DECOMP=1 but no pret/pokefirered checkout was found (POKEFIRERED)")
        pytest.skip("no pret/pokefirered checkout (set POKEFIRERED=<path>)")
    proc = subprocess.run([sys.executable, str(ROOT / "tools" / f"{name}.py"), str(decomp)], capture_output=True, text=True, cwd=ROOT, timeout=600)
    assert proc.returncode == 0, proc.stderr[-2000:]
    on_disk = (ROOT / target).read_text()
    assert proc.stdout == on_disk, (f"{target} differs from what tools/{name}.py generates from the decomp: either it was edited by hand (move hand code out of generated files) "
                                    f"or the generator / decomp changed (regenerate: python tools/{name}.py > {target})")
