"""``ANALYZE`` after mass changes and the autovacuum thresholds of the large tables."""

import asyncio
from collections.abc import AsyncIterator

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from yamm.shared.database import DatabaseSettings, create_engine
from yamm.shared.db_maintenance import analyze_changed, analyze_database

PROBE = "db_maintenance_probe"


@pytest.fixture
async def engine(test_database: DatabaseSettings) -> AsyncIterator[AsyncEngine]:
    engine = create_engine(test_database)
    async with engine.begin() as conn:
        await conn.execute(text(f"DROP TABLE IF EXISTS {PROBE}"))
        await conn.execute(text(f"CREATE TABLE {PROBE} (id int)"))
    try:
        yield engine
    finally:
        async with engine.begin() as conn:
            await conn.execute(text(f"DROP TABLE IF EXISTS {PROBE}"))
        await engine.dispose()


async def _changed_rows(engine: AsyncEngine) -> int:
    async with engine.connect() as conn:
        value = await conn.scalar(
            text("SELECT n_mod_since_analyze FROM pg_stat_user_tables WHERE relname = :t"),
            {"t": PROBE},
        )
    return value or 0


async def _insert(engine: AsyncEngine, rows: int) -> None:
    """Insert ``rows`` rows and wait until the server's statistics count them."""
    async with engine.connect() as conn:
        await conn.execute(text(f"INSERT INTO {PROBE} SELECT generate_series(1, {rows})"))
        await conn.commit()
        await conn.execute(text("SELECT pg_stat_force_next_flush()"))
        await conn.commit()
    for _ in range(150):
        if await _changed_rows(engine) >= rows:
            return
        await asyncio.sleep(0.1)
    pytest.fail("the statistics never counted the inserted rows")


async def test_analyze_changed_takes_only_tables_with_enough_changes(engine: AsyncEngine) -> None:
    await _insert(engine, 20)
    assert PROBE not in await analyze_changed(engine, min_rows=1000)

    await _insert(engine, 1000)
    assert PROBE in await analyze_changed(engine, min_rows=1000)
    assert await _changed_rows(engine) == 0
    async with engine.connect() as conn:
        analysed = await conn.scalar(
            text("SELECT last_analyze IS NOT NULL FROM pg_stat_user_tables WHERE relname = :t"),
            {"t": PROBE},
        )
    assert analysed
    assert PROBE not in await analyze_changed(engine, min_rows=1000)


async def test_analyze_database_gives_every_table_statistics(engine: AsyncEngine) -> None:
    await _insert(engine, 10)
    await analyze_database(engine)
    async with engine.connect() as conn:
        rows = await conn.scalar(
            text("SELECT reltuples FROM pg_class WHERE relname = :t"), {"t": PROBE}
        )
    assert rows == 10


async def test_large_tables_are_vacuumed_and_analysed_earlier(engine: AsyncEngine) -> None:
    async with engine.connect() as conn:
        options = dict(
            (
                await conn.execute(
                    text(
                        "SELECT relname, reloptions FROM pg_class"
                        " WHERE relname IN ('catalog_images', 'image_embeddings', 'jobs')"
                    )
                )
            ).all()
        )
    for table in ("catalog_images", "image_embeddings"):
        assert "autovacuum_vacuum_scale_factor=0.05" in options[table]
        assert "autovacuum_analyze_scale_factor=0.02" in options[table]
    assert options["jobs"] is None
