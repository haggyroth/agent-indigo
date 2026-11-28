"""The cartridge save is file-backed, so anything that boots from a .sav must boot from a COPY unless it asks to write through (#464)."""
import os

from game.boot_save import boot_copy


def test_boot_copy_is_a_separate_file_with_the_same_name_and_bytes(tmp_path):
    src = tmp_path / "work.sav"
    src.write_bytes(b"\x01\x02\x03")
    dst = boot_copy(src)
    assert dst != str(src) and os.path.basename(dst) == "work.sav"
    assert open(dst, "rb").read() == b"\x01\x02\x03"


def test_writing_the_copy_never_touches_the_original(tmp_path):
    src = tmp_path / "work.sav"
    src.write_bytes(b"original")
    dst = boot_copy(src)
    with open(dst, "wb") as f:                     # what an in-game save does to the file the core was booted from
        f.write(b"overwritten")
    assert src.read_bytes() == b"original"


def test_every_copy_gets_its_own_directory(tmp_path):
    src = tmp_path / "work.sav"
    src.write_bytes(b"x")
    assert os.path.dirname(boot_copy(src)) != os.path.dirname(boot_copy(src))
