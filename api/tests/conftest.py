from __future__ import annotations

import os
import socket
import tempfile

import pytest
from fastapi.testclient import TestClient

from pokerapi.main import create_app
from pokerapi.settings import Settings

# CI also runs the suite against Postgres by setting TEST_DATABASE_URL.
_TMP = tempfile.mkdtemp(prefix="pokerapi-test-")
DATABASE_URL = os.environ.get("TEST_DATABASE_URL") or f"sqlite:///{_TMP}/test.db"


def make_client(**overrides) -> TestClient:
    base = dict(
        rate_limit_per_min=0,
        # Every test shares one database and one test address, so the per-address game cap
        # would otherwise count games made by other tests. Its own tests turn it on.
        games_per_ip_day=0,
        allowed_origins=["http://localhost:3000"],
        database_url=DATABASE_URL,
    )
    base.update(overrides)
    return TestClient(create_app(Settings(**base)))


@pytest.fixture()
def client() -> TestClient:
    with make_client() as c:
        yield c


_LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1", "testserver"}
_PROXY_VARS = ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy")


@pytest.fixture(autouse=True)
def no_real_network(monkeypatch):
    """No test may reach a real API. A network proxy can add real keys to requests, so a
    placeholder key is no protection: requests go direct and only local names resolve."""
    for var in _PROXY_VARS:
        monkeypatch.delenv(var, raising=False)
    real_getaddrinfo = socket.getaddrinfo

    def local_only(host, *args, **kwargs):
        name = host.decode() if isinstance(host, bytes) else host
        if name not in _LOCAL_HOSTS:
            raise OSError(f"tests must not call a real API ({name})")
        return real_getaddrinfo(host, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", local_only)
