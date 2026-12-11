"""HNSW indexes: changes counted by triggers, rebuilt when worn; compacting tables."""

from collections.abc import AsyncIterator

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from yamm import db_cli
from yamm.shared.database import DatabaseSettings, create_engine
from yamm.shared.db_maintenance import (
    MaintenanceOptions,
    analyze_database,
    bloated_tables,
    compact,
    maintain,
)
from yamm.shared.instance import InstanceLock, InstanceLockedError
from yamm.shared.vector_indexes import IndexChurn, index_churn, rebuild

CNN = "image_embeddings"


@pytest.fixture
async def engine(test_database: DatabaseSettings) -> AsyncIterator[AsyncEngine]:
    engine = create_engine(test_database)

    async def clear() -> None:
        async with engine.begin() as conn:
            await conn.execute(text("TRUNCATE image_embeddings, vector_index_churn"))

    await clear()
    try:
        yield engine
    finally:
        await clear()
        await engine.dispose()


async def _add(engine: AsyncEngine, count: int) -> None:
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO image_embeddings (file_path, embedding, model_name)"
                " SELECT '/m/' || i || '.jpg',"
                " array_fill((i % 97 + 1)::real / 97, ARRAY[1024])::halfvec, 'cnn'"
                " FROM generate_series(1, :n) i"
            ),
            {"n": count},
        )


async def _churn(engine: AsyncEngine) -> IndexChurn:
    return next(c for c in await index_churn(engine) if c.table == CNN)


async def test_deleted_and_replaced_vectors_are_counted(engine: AsyncEngine) -> None:
    await _add(engine, 5)
    async with engine.begin() as conn:
        await conn.execute(text("DELETE FROM image_embeddings WHERE file_path = '/m/1.jpg'"))
        await conn.execute(
            text(
                "UPDATE image_embeddings SET model_name = 'x'"
                " WHERE file_path IN ('/m/2.jpg', '/m/3.jpg')"
            )
        )
        # yamm-reset empties the counter table but keeps the embeddings: counting goes on
        await conn.execute(text("TRUNCATE vector_index_churn"))
        await conn.execute(text("DELETE FROM image_embeddings WHERE file_path = '/m/4.jpg'"))
    churn = await _churn(engine)
    assert churn.changed == 1 and churn.rebuilt_at is None
    async with engine.begin() as conn:
        await conn.execute(text("DELETE FROM image_embeddings WHERE file_path = '/m/5.jpg'"))
    assert (await _churn(engine)).changed == 2


async def test_parameters_are_explicit(engine: AsyncEngine) -> None:
    async with engine.connect() as conn:
        options = (
            await conn.execute(
                text("SELECT reloptions FROM pg_class WHERE relname LIKE '%_embedding_hnsw'")
            )
        ).scalars()
    assert all(o == ["m=16", "ef_construction=64"] for o in options)


def test_an_index_is_due_from_the_threshold_on_large_tables_only() -> None:
    def churn(rows: int, changed: int) -> IndexChurn:
        return IndexChurn(CNN, "ix", rows, changed, None, 0)

    assert churn(10_000, 2_000).due(0.2)
    assert not churn(10_000, 1_999).due(0.2)
    assert not churn(500, 400).due(0.2)  # a small graph is cheap to search anyway
    assert churn(0, 5).ratio == 0.0


async def test_maintenance_rebuilds_a_worn_index_online(engine: AsyncEngine) -> None:
    await _add(engine, 1200)
    await analyze_database(engine)
    options = MaintenanceOptions(reindex_threshold=0.2, reindex_memory="128MB")
    assert (await maintain(engine, options=options)).reindexed == []

    async with engine.begin() as conn:
        await conn.execute(text("UPDATE image_embeddings SET model_name = 'new' WHERE id % 4 = 0"))
    assert (await _churn(engine)).ratio >= 0.2
    result = await maintain(engine, options=options)
    assert result.reindexed == [CNN]
    churn = await _churn(engine)
    assert churn.changed == 0 and churn.rebuilt_at is not None
    # never by the threshold 0
    async with engine.begin() as conn:
        await conn.execute(text("UPDATE image_embeddings SET model_name = 'again'"))
    assert (await maintain(engine, options=MaintenanceOptions(reindex_threshold=0))).reindexed == []
    await rebuild(engine, CNN)
    assert (await _churn(engine)).changed == 0


async def test_compact_rewrites_bloated_tables_and_refuses_with_a_server(
    engine: AsyncEngine, test_database: DatabaseSettings, capsys: pytest.CaptureFixture[str]
) -> None:
    await _add(engine, 1200)
    async with engine.begin() as conn:
        await conn.execute(text("DELETE FROM image_embeddings WHERE id % 2 = 0"))
        await conn.execute(text("SELECT pg_stat_force_next_flush()"))
    with pytest.raises(ValueError, match="no table"):
        await compact(engine, ["nope"])
    assert await compact(engine, [CNN]) > 0
    assert (await _churn(engine)).changed == 0  # VACUUM FULL rebuilt the index too
    assert CNN not in await bloated_tables(engine)

    options = MaintenanceOptions()
    held = InstanceLock(engine)
    await held.acquire()
    try:
        with pytest.raises(InstanceLockedError):
            await db_cli.run("compact", test_database, options=options, jobs_days=0, tables=[CNN])
    finally:
        await held.release()
    shown = await db_cli.run(
        "compact", test_database, options=options, jobs_days=0, tables=[CNN], dry_run=True
    )
    assert shown == {"tables": [CNN]}
    assert "would compact image_embeddings" in capsys.readouterr().out


async def test_reindex_command_shows_and_rebuilds(
    engine: AsyncEngine, test_database: DatabaseSettings, capsys: pytest.CaptureFixture[str]
) -> None:
    await _add(engine, 10)
    options = MaintenanceOptions()
    due = await db_cli.run("reindex", test_database, options=options, jobs_days=0, dry_run=True)
    assert due == {"due": []}
    assert "ix_image_embeddings_embedding_hnsw" in capsys.readouterr().out
    done = await db_cli.run("reindex", test_database, options=options, jobs_days=0, force=True)
    assert done == {"rebuilt": [CNN, "image_clip_embeddings"]}
