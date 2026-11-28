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
