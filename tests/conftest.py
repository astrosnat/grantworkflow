"""Shared fixtures, and guards that keep tests away from live services."""

import os
import socket
import subprocess
from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"


class LiveAccessError(BaseException):
    """A test tried to reach a live service.

    Derives from BaseException so that code under test cannot swallow it with
    ``except Exception`` and let the test pass.
    """


def _program_name(args) -> str:
    if isinstance(args, (str, bytes, os.PathLike)):
        text = os.fsdecode(args).strip()
        # A plain string may be a bare path containing spaces or a full command line.
        first = text[1:].split('"', 1)[0] if text.startswith('"') else text.split(" --", 1)[0]
        candidates = [first, text.split()[0] if text else ""]
    else:
        candidates = [os.fsdecode(args[0])] if args else []
    names = {Path(c.replace("\\", "/")).name.lower() for c in candidates}
    return "claude" if any(n.split(".")[0] == "claude" for n in names) else ""


@pytest.fixture(autouse=True)
def block_live_services(monkeypatch):
    """Fail any test that opens a network connection or starts Claude Code."""

    def no_network(*args, **kwargs):
        raise LiveAccessError("Tests must not use the network. Use httpx.MockTransport.")

    monkeypatch.setattr(socket.socket, "connect", no_network)
    monkeypatch.setattr(socket.socket, "connect_ex", no_network)
    monkeypatch.setattr(socket, "getaddrinfo", no_network)

    real_init = subprocess.Popen.__init__

    def guarded_init(self, args, *rest, **kwargs):
        if _program_name(args) or _program_name(kwargs.get("executable") or ""):
            # Popen.__del__ reads this attribute even when __init__ fails.
            self._child_created = False
            raise LiveAccessError("Tests must not start Claude Code. Use a fake process.")
        real_init(self, args, *rest, **kwargs)

    monkeypatch.setattr(subprocess.Popen, "__init__", guarded_init)


@pytest.fixture
def load_fixture():
    """Return a function that reads a file under tests/fixtures as bytes."""

    def load(relative_path: str) -> bytes:
        return (FIXTURES / relative_path).read_bytes()

    return load
