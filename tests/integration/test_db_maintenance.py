"""``ANALYZE`` after mass changes, the autovacuum thresholds and scheduled maintenance."""

import asyncio
from collections.abc import AsyncIterator

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from yamm.shared.database import DatabaseSettings, create_engine
from yamm.shared.db_maintenance import (
    MaintenanceProgress,
    analyze_changed,
    analyze_database,
    database_status,
    maintain,
    prunable_embeddings,
    prunable_removed_files,
    prune_embeddings,
    restore_statistics,
    statistics_lost,
)
from yamm.shared.jobs import JobCancelledError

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


async def _paths(engine: AsyncEngine) -> set[str]:
    async with engine.connect() as conn:
        return set((await conn.execute(text("SELECT file_path FROM image_embeddings"))).scalars())


#: tables the pruning test fills (the test database is shared by later tests)
_PRUNE_TABLES = ("image_embeddings", "catalog_removed_files", "catalog_removed")


@pytest.fixture
async def pruning(engine: AsyncEngine) -> AsyncIterator[AsyncEngine]:
    async def clear() -> None:
        async with engine.begin() as conn:
            for table in _PRUNE_TABLES:
                await conn.execute(text(f"DELETE FROM {table}"))

    await clear()
    try:
        yield engine
    finally:
        await clear()


async def test_maintain_prunes_removed_images_embeddings_vacuums_and_records(
    pruning: AsyncEngine,
) -> None:
    engine = pruning
    vector = "[" + ",".join(["0.1"] * 1024) + "]"
    async with engine.begin() as conn:
        for path in (
            "/m/removed.jpg",
            "/m/dt_removed.jpg",
            "/m/recently_removed.jpg",
            "/m/never_imported.jpg",
        ):
            await conn.execute(
                text(
                    "INSERT INTO image_embeddings (file_path, embedding, model_name)"
                    " VALUES (:p, CAST(:v AS halfvec), 'cnn')"
                ),
                {"p": path, "v": vector},
            )
        await conn.execute(
            text(
                "INSERT INTO catalog_removed_files (path, removed_at) VALUES"
                " ('/m/removed.jpg', now() - interval '40 days'),"
                " ('/m/recently_removed.jpg', now() - interval '3 days')"
            )
        )
        await conn.execute(
            text(
                "INSERT INTO catalog_removed (darktable_id, path, action, removed_at)"
                " VALUES (1, '/m/dt_removed.jpg', 'remove', now() - interval '31 days')"
            )
        )
    assert await prunable_embeddings(engine) == (2, 1)
    assert await prunable_removed_files(engine) == 1  # /m is gone; only after the grace
    progress = MaintenanceProgress()
    result = await maintain(engine, progress)

    # yamm-reset keeps the embeddings of files never in the catalog; a recently removed
    # image keeps its embedding for the grace period
    assert await _paths(engine) == {"/m/never_imported.jpg", "/m/recently_removed.jpg"}
    assert (result.pruned_embeddings, result.waiting_embeddings) == (2, 1)
    # the file of the long removed image is gone: its entry is forgotten after the
    # embeddings were pruned; the recent one stays for the grace period
    assert result.pruned_removed_files == 1
    async with engine.connect() as conn:
        left = set((await conn.execute(text("SELECT path FROM catalog_removed_files"))).scalars())
    assert left == {"/m/recently_removed.jpg"}
    assert result.tables == progress.total == progress.done > 10
    assert progress.phase == "done"
    async with engine.connect() as conn:
        row = (
            await conn.execute(
                text("SELECT maintenance_at, maintenance_result FROM catalog_info WHERE id = 1")
            )
        ).one()
        vacuumed = await conn.scalar(
            text("SELECT last_vacuum IS NOT NULL FROM pg_stat_user_tables WHERE relname = :t"),
            {"t": PROBE},
        )
    assert row.maintenance_at is not None
    assert row.maintenance_result["pruned_embeddings"] == 2
    assert vacuumed

    # without a grace period the recently removed image goes too
    assert await prune_embeddings(engine, after_days=0) == 1
    assert await _paths(engine) == {"/m/never_imported.jpg"}


async def test_database_status_reports_tables_settings_and_schedule(engine: AsyncEngine) -> None:
    await _insert(engine, 50)
    await analyze_database(engine)
    status = await database_status(engine)
    tables = {t.name: t for t in status.tables}
    assert tables[PROBE].live_rows == 50
    assert tables[PROBE].last_analyze is not None
    assert status.size > 0 and not status.stats_lost
    names = {s.name for s in status.settings}
    assert {"shared_buffers", "maintenance_work_mem"} <= names
    assert status.maintenance_days == 7


async def test_maintain_stops_between_tables_when_cancelled(engine: AsyncEngine) -> None:
    progress = MaintenanceProgress()
    calls = 0

    def check() -> None:
        nonlocal calls
        calls += 1
        if calls == 3:
            raise JobCancelledError("cancelled")

    with pytest.raises(JobCancelledError):
        await maintain(engine, progress, check)
    assert progress.done == 2


async def test_lost_statistics_are_noticed_and_restored(
    engine: AsyncEngine, test_database: DatabaseSettings
) -> None:
    await _insert(engine, 30)
    await analyze_database(engine)
    assert not await statistics_lost(engine)
    # what a crash does: the counters (and the record of past runs) start from zero
    async with engine.connect() as conn:
        await conn.execute(text("SELECT pg_stat_reset()"))
        await conn.commit()
    assert await statistics_lost(engine)
    assert (await database_status(engine)).stats_lost

    assert await restore_statistics(test_database)
    assert not await statistics_lost(engine)
    assert not await restore_statistics(test_database)
