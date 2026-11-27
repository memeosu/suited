from __future__ import annotations

import os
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
        allowed_origins=["http://localhost:3000"],
        database_url=DATABASE_URL,
    )
    base.update(overrides)
    return TestClient(create_app(Settings(**base)))


@pytest.fixture()
def client() -> TestClient:
    with make_client() as c:
        yield c
