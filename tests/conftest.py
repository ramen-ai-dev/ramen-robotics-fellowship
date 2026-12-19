"""Offline by default: every test proves it made no network call.

Sockets are disabled for the whole suite. A test that genuinely needs the network
must be marked ``@pytest.mark.live`` and is deselected unless it is asked for by name
or with ``-m live``.
"""
from __future__ import annotations

import socket

import pytest

_REAL_SOCKET = socket.socket
_REAL_CREATE_CONNECTION = socket.create_connection


class NetworkUseInOfflineTest(RuntimeError):
    """Raised when a test opens a socket while the guard is active."""


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "live: test needs real network access (deselected by default)")


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Skip live tests unless -m live was asked for."""
    if "live" in (config.getoption("-m") or ""):
        return
    skip = pytest.mark.skip(reason="needs network; run with -m live")
    for item in items:
        if "live" in item.keywords:
            item.add_marker(skip)


@pytest.fixture(autouse=True)
def _no_network(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Block socket creation for every test that is not marked live."""
    if "live" in request.keywords:
        return

    def blocked(*args: object, **kwargs: object) -> None:
        raise NetworkUseInOfflineTest(
            "this test opened a socket; the suite is offline by default. "
            "Mark it @pytest.mark.live if the network is genuinely required."
        )

    monkeypatch.setattr(socket, "socket", blocked)
    monkeypatch.setattr(socket, "create_connection", blocked)
