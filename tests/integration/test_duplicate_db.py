"""Integration tests against a real PostgreSQL (``docker compose up -d``).

Skipped when the database is unreachable. Override the URL via ``YAMM_TEST_DATABASE_URL``.
Every test runs inside a transaction that is rolled back afterwards.
"""

import asyncio
import os
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from alembic import command
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.duplicate_viewer.models import EMBEDDING_DIM, ImageEmbedding
from yamm.apps.duplicate_viewer.service import (
    find_duplicates_of,
    upsert_embedding,
    upsert_embeddings,
)
from yamm.initdb import alembic_config, create_schema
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


def _vec(*head: float) -> list[float]:
    return [*head, *([0.0] * (EMBEDDING_DIM - len(head)))]


async def test_upsert_and_find_duplicates(session: AsyncSession) -> None:
    await upsert_embeddings(
        session,
        {
            Path("/t/a.png"): _vec(1.0, 0.0),
            Path("/t/a_copy.png"): _vec(0.99, 0.05),
            Path("/t/other.png"): _vec(0.0, 1.0),
        },
        "test",
    )
    matches = await find_duplicates_of(session, Path("/t/a.png"))
    assert [m.file_path for m in matches] == [Path("/t/a_copy.png")]
    assert 0 < matches[0].distance < 0.01


async def test_upsert_updates_existing_row(session: AsyncSession) -> None:
    await upsert_embedding(session, Path("/t/x.png"), _vec(1.0), "v1")
    await upsert_embedding(session, Path("/t/x.png"), _vec(0.0, 1.0), "v2")
    row = await session.get(ImageEmbedding, await _id(session, "/t/x.png"))
    assert row is not None
    assert (row.model_name, row.embedding[1]) == ("v2", 1.0)


async def _id(session: AsyncSession, path: str) -> int:
    result = await session.scalar(select(ImageEmbedding.id).where(ImageEmbedding.file_path == path))
    assert result is not None
    return result


async def test_models_match_migrations(session: AsyncSession) -> None:
    """Fail when a model changed without a new ``alembic revision --autogenerate``."""
    await asyncio.to_thread(command.check, alembic_config(URL))
