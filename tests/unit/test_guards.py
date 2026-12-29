"""The guards in conftest.py must work, or other tests could reach live services."""

import socket
import subprocess
import sys

import httpx
import pytest

from conftest import LiveAccessError


def test_http_request_is_blocked():
    with pytest.raises(LiveAccessError):
        httpx.get("https://example.org")


def test_direct_socket_is_blocked():
    with socket.socket() as sock, pytest.raises(LiveAccessError):
        sock.connect(("192.0.2.1", 80))


@pytest.mark.parametrize(
    "command",
    [
        ["claude", "--version"],
        [r"C:\Program Files\Claude\claude.exe", "-p"],
        ["/usr/local/bin/claude", "-p"],
        "claude --version",
        "claude.cmd -p",
    ],
)
def test_starting_claude_is_blocked(command):
    with pytest.raises(LiveAccessError):
        subprocess.run(command)


def test_other_programs_and_mock_transport_still_work():
    assert subprocess.run([sys.executable, "-c", "pass"]).returncode == 0

    transport = httpx.MockTransport(lambda request: httpx.Response(200, text="ok"))
    with httpx.Client(transport=transport) as client:
        assert client.get("https://example.org").text == "ok"
