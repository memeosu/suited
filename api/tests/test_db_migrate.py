"""Copies of the API that start together migrate one at a time (``db.upgrade``'s advisory lock).

Needs PostgreSQL: CI sets TEST_DATABASE_URL. Each run makes a fresh database, so the migrations
really race, and drops it afterwards.
"""

from __future__ import annotations

import os
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url

from pokerapi.db import make_engine, normalise_url, upgrade

URL = os.environ.get("TEST_DATABASE_URL", "")
pytestmark = pytest.mark.skipif(
    not URL.startswith(("postgres://", "postgresql")), reason="needs PostgreSQL"
)


@pytest.fixture
def fresh_database():
    admin_url = make_url(normalise_url(URL))
    name = f"migrate_{uuid.uuid4().hex[:12]}"
    admin = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    try:
        yield admin_url.set(database=name).render_as_string(hide_password=False)
    finally:
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()


def test_replicas_starting_together_all_migrate(fresh_database):
    engines = [make_engine(fresh_database) for _ in range(4)]
    try:
        with ThreadPoolExecutor(len(engines)) as pool:
            errors = [f.exception() for f in [pool.submit(upgrade, e) for e in engines]]
        assert errors == [None] * len(engines)
        tables = set(inspect(engines[0]).get_table_names())
        assert {"games", "hands", "doc_chunks", "alembic_version"} <= tables
        with engines[0].connect() as conn:
            assert conn.execute(text("select count(*) from alembic_version")).scalar() == 1
    finally:
        for engine in engines:
            engine.dispose()
