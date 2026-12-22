"""The network guard (netguard.py), in its own file: the audit hook can never be removed again,
so it must be installed only after every test that needs a subprocess has run. This file sorts last.
"""
import os, socket, subprocess

import pytest

from common.netguard import Blocked, install_network_guard

_installed = []


@pytest.fixture(autouse=True)
def guard():
    """Installed at run time, never at import: the hook stays for the whole process."""
    if not _installed:
        install_network_guard()
        _installed.append(1)


def test_the_guard_refuses_outside_addresses():
    with pytest.raises(Blocked, match=r"(socket\.connect|dns) -> 1\.1\.1\.1"):
        socket.create_connection(("1.1.1.1", 443), 1)
    with pytest.raises(Blocked, match="dns -> example.com"):
        socket.getaddrinfo("example.com", 443)
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    with pytest.raises(Blocked, match="socket.sendto -> 8.8.8.8"):
        s.sendto(b"x", ("8.8.8.8", 53))


def test_the_guard_allows_the_container_neighbourhood():
    with pytest.raises(ConnectionRefusedError):     # allowed through the guard; nothing listens on port 1
        socket.create_connection(("127.0.0.1", 1), 1)
    with pytest.raises(socket.gaierror):            # allowed through the guard; the name does not resolve here
        socket.getaddrinfo("qdrant", 6333)


def test_no_service_can_start_another_program():
    for call in (lambda: subprocess.run(["echo", "hi"]), lambda: os.system("echo hi"),
                 lambda: os.execv("/bin/echo", ["echo"])):
        with pytest.raises(Blocked):
            call()
