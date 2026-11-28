"""Boot from a COPY of a battery save (#464).

libmgba's cartridge save is file-backed: `NativeMGBAClient.load_save(path)` opens `path` read-write, so any in-game save during the run (the `save_game` tool, the Cable Club's
"Would you like to save?", a Pokémon Center / PC flow) rewrites the file the run was booted from. A run that is *meant* to persist into its save (a real `python main.py` play-through)
asks for that explicitly; everything else (evals, tests, scripted runs, fixture builders) boots from a throw-away copy so a fixture or the player's own save can never be touched.

Light on purpose (stdlib only): importable where the compiled binding is absent.
"""
import atexit
import shutil
import tempfile
from pathlib import Path


def boot_copy(path) -> str:
    """Copy the battery save at `path` into a private temp directory (same file name) and return the copy's path. The directory is removed at interpreter exit."""
    src = Path(path).expanduser()
    tmp = Path(tempfile.mkdtemp(prefix="boot-save-"))
    atexit.register(shutil.rmtree, tmp, ignore_errors=True)
    dst = tmp / src.name
    shutil.copyfile(src, dst)
    return str(dst)
