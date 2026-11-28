"""TwoCoreLink.with_partner must not leave a half-built pair behind when the settle run stalls (#468). Hardware-free: the compiled link module and the emulator are faked."""
import sys
from types import SimpleNamespace

import pytest


class FakeLib:
    def __init__(self):
        self.created = False
        self.attached = 0
        self.destroyed = 0

    def link_create(self):
        if self.created:
            return 1
        self.created = True
        return 0

    def link_attach(self, h):
        self.attached += 1
        return self.attached - 1

    def link_destroy(self):
        self.created = False
        self.attached = 0
        self.destroyed += 1

    def link_run_keys(self, *a):
        return 0


class FakeClient:
    def __init__(self, *a, **k):
        self._h = object()
        self.closed = False

    def load_state_file(self, path):
        return True

    def close(self):
        self.closed = True


@pytest.fixture
def world(monkeypatch):
    lib = FakeLib()
    monkeypatch.setitem(sys.modules, "game._mgba_link", SimpleNamespace(lib=lib))
    monkeypatch.setitem(sys.modules, "game.mgba_core", SimpleNamespace(NativeMGBAClient=FakeClient))
    from game import link
    return lib, link


def test_a_stalled_settle_run_closes_the_pair(world, monkeypatch):
    lib, link = world
    main = FakeClient()
    monkeypatch.setattr(link.TwoCoreLink, "run", lambda self, *a, **k: (_ for _ in ()).throw(link.LinkError("stalled")))
    with pytest.raises(link.LinkError, match="stalled"):
        link.TwoCoreLink.with_partner(main, "rom.gba", "partner.ss1")
    assert lib.destroyed == 1 and not lib.created                        # the lockstep is gone: a later link can be created
    assert "run_frames" not in main.__dict__                             # the main client steps on its own again
    assert not main.closed                                               # …and is not closed: it is the main runtime's core


def test_a_later_link_works_after_a_stalled_one(world, monkeypatch):
    lib, link = world
    main = FakeClient()
    real_run = link.TwoCoreLink.run
    monkeypatch.setattr(link.TwoCoreLink, "run", lambda self, *a, **k: (_ for _ in ()).throw(link.LinkError("stalled")))
    with pytest.raises(link.LinkError):
        link.TwoCoreLink.with_partner(main, "rom.gba", "partner.ss1")
    monkeypatch.setattr(link.TwoCoreLink, "run", real_run)
    pair = link.TwoCoreLink.with_partner(main, "rom.gba", "partner.ss1")      # was: "a link already exists in this process"
    assert lib.created and main.__dict__.get("run_frames") is not None
    pair.close()
    assert not lib.created and "run_frames" not in main.__dict__


# ── a link failure leaves evidence (#487) ───────────────────────────────────────────────────────────────────────

class FakeCore:
    def __init__(self, cb):
        self.cb = cb

    def read32(self, a):
        return self.cb

    def save_state_file(self, path):
        open(path, "wb").write(b"state")
        return True

    def framebuffer_png(self):
        return b"\x89PNG"


def test_a_failure_writes_both_cores_state_screens_and_the_last_key_steps(world, monkeypatch, tmp_path):
    _lib, link = world
    monkeypatch.setattr(link, "FAILURE_DIR", tmp_path)
    pair = SimpleNamespace(clients=[FakeCore(0x8137ec1), FakeCore(0x804d639)], maps=lambda: [(5, 5), (5, 5)], frame_counters=lambda: [10, 12],
                           sio_modes=lambda: [2, 2], history=[(1, 1, 6, 24), (0, 0, 0, 30)])
    err = link._failure(pair, "the trade screen did not close")
    assert isinstance(err, link.LinkError) and "evidence:" in str(err)
    (d,) = list(tmp_path.iterdir())
    assert sorted(p.name for p in d.iterdir()) == ["core0.png", "core0.ss1", "core1.png", "core1.ss1", "notes.txt"]
    notes = (d / "notes.txt").read_text()
    assert "0x8137ec1" in notes and "0x804d639" in notes and "(1, 1, 6, 24)" in notes


def test_capturing_evidence_never_hides_the_original_failure(world, monkeypatch, tmp_path):
    _lib, link = world
    monkeypatch.setattr(link, "FAILURE_DIR", tmp_path)
    err = link._failure(SimpleNamespace(clients=[object()]), "the trade never finished")          # a pair that cannot be inspected
    assert isinstance(err, link.LinkError) and str(err).startswith("the trade never finished")
