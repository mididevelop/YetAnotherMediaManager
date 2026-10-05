"""Fixtures for integration tests against a real PostgreSQL (``docker compose up -d``).

Skipped when the database is unreachable. Override the URL via ``YAMM_TEST_DATABASE_URL``.
Every test runs inside a transaction that is rolled back afterwards.
"""

import os
from collections.abc import AsyncIterator

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.initdb import create_schema
from yamm.shared.database import DatabaseSettings, create_engine

URL = os.environ.get("YAMM_TEST_DATABASE_URL", DatabaseSettings().url)


@pytest.fixture
async def session() -> AsyncIterator[AsyncSession]:
    settings = DatabaseSettings(url=URL)
    try:
        await create_schema(settings)
    except OSError as exc:
        pytest.skip(f"database not reachable: {exc}")
    engine = create_engine(settings)
    async with engine.connect() as conn:
        trans = await conn.begin()
        async with AsyncSession(bind=conn, expire_on_commit=False) as s:
            yield s
        await trans.rollback()
    await engine.dispose()
