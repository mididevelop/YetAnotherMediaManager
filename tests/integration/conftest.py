"""Fixtures for integration tests against a real PostgreSQL (``docker compose up -d``).

They use their own database ``yamm_test`` on the configured server, dropped and
recreated (and migrated) once per test run; the real ``yamm`` database is never touched.
Override via ``YAMM_TEST_DATABASE_URL`` (its name must end with ``_test``). Skipped when
the server is unreachable. Every test using ``session`` runs inside a transaction that
is rolled back afterwards.
"""

import os
from collections.abc import AsyncIterator

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from tests.db import recreate_database, run_async, with_database
from yamm.shared.database import DatabaseSettings, create_engine

URL = os.environ.get("YAMM_TEST_DATABASE_URL", with_database(DatabaseSettings().url, "yamm_test"))


@pytest.fixture(scope="session")
def test_database() -> DatabaseSettings:
    """Return settings for the freshly created and migrated test database."""
    try:
        return run_async(recreate_database(URL))
    except OSError as exc:
        pytest.skip(f"database not reachable: {exc}")


@pytest.fixture
async def session(test_database: DatabaseSettings) -> AsyncIterator[AsyncSession]:
    engine = create_engine(test_database)
    async with engine.connect() as conn:
        trans = await conn.begin()
        async with AsyncSession(bind=conn, expire_on_commit=False) as s:
            yield s
        await trans.rollback()
    await engine.dispose()
