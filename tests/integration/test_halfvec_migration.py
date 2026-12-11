"""Migration ``halfvec``: vectors kept, columns and HNSW indexes converted, both ways."""

import asyncio

import pytest
from alembic import command
from sqlalchemy import text

from tests.db import recreate_database, run_async, with_database
from yamm.initdb import alembic_config, create_schema
from yamm.shared.database import DatabaseSettings, create_engine

DB = "yamm_halfvec_test"
BEFORE = "f3b5d7e9a135"
TABLES = {
    "image_embeddings": ("ix_image_embeddings_embedding_hnsw", 1024),
    "image_clip_embeddings": ("ix_image_clip_embeddings_embedding_hnsw", 768),
}


async def _fill(db: DatabaseSettings) -> None:
    engine = create_engine(db)
    try:
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO image_embeddings (file_path, embedding, model_name)"
                    " SELECT '/m/' || i || '.jpg', array_fill(i::real / 7, ARRAY[1024])::vector,"
                    " 'cnn' FROM generate_series(1, 3) i"
                )
            )
            image_id = await conn.scalar(
                text(
                    "INSERT INTO catalog_images (path, source_path, folder, filename, version,"
                    " rating, rejected, color_labels)"
                    " VALUES ('/m/1.jpg', '/m/1.jpg', '/m', '1.jpg', 0, 0, false, '{}')"
                    " RETURNING id"
                )
            )
            await conn.execute(
                text(
                    "INSERT INTO image_clip_embeddings (image_id, embedding, model_name)"
                    " VALUES (:id, array_fill(0.1::real, ARRAY[768])::vector, 'siglip')"
                ),
                {"id": image_id},
            )
            await conn.execute(text("UPDATE vector_index_churn SET changed = 99"))
    finally:
        await engine.dispose()


async def _state(db: DatabaseSettings) -> dict[str, tuple[str, str, int]]:
    """Return per table: column type, index definition, rows."""
    engine = create_engine(db)
    try:
        async with engine.connect() as conn:
            state = {}
            for table, (index, _) in TABLES.items():
                kind = await conn.scalar(
                    text(
                        "SELECT format_type(atttypid, atttypmod) FROM pg_attribute"
                        " WHERE attrelid = CAST(:t AS regclass) AND attname = 'embedding'"
                    ),
                    {"t": table},
                )
                ddl = await conn.scalar(
                    text("SELECT indexdef FROM pg_indexes WHERE indexname = :i"), {"i": index}
                )
                rows = await conn.scalar(text(f"SELECT count(*) FROM {table}"))
                state[table] = (str(kind), str(ddl), int(rows or 0))
            return state
    finally:
        await engine.dispose()


async def _cnn_values(db: DatabaseSettings) -> list[float]:
    engine = create_engine(db)
    try:
        async with engine.connect() as conn:
            rows = await conn.execute(
                text("SELECT embedding::text FROM image_embeddings ORDER BY file_path")
            )
            return [float(value[1:-1].split(",")[0]) for (value,) in rows]
    finally:
        await engine.dispose()


async def _churn(db: DatabaseSettings) -> list[tuple[str, int, bool]]:
    engine = create_engine(db)
    try:
        async with engine.connect() as conn:
            rows = await conn.execute(
                text(
                    "SELECT table_name, changed, rebuilt_at IS NOT NULL"
                    " FROM vector_index_churn ORDER BY table_name"
                )
            )
            return [(t, c, r) for t, c, r in rows]
    finally:
        await engine.dispose()


def test_vectors_become_halfvec_and_back(test_database: DatabaseSettings) -> None:
    db = run_async(recreate_database(with_database(test_database.url, DB)))
    config = alembic_config(db.url)
    run_async(asyncio.to_thread(command.downgrade, config, BEFORE))
    assert {t: s[0] for t, s in run_async(_state(db)).items()} == {
        "image_embeddings": "vector(1024)",
        "image_clip_embeddings": "vector(768)",
    }
    run_async(_fill(db))

    run_async(create_schema(db))
    state = run_async(_state(db))
    for table, (_, dim) in TABLES.items():
        kind, ddl, rows = state[table]
        assert kind == f"halfvec({dim})"
        assert "USING hnsw (embedding halfvec_cosine_ops)" in ddl
        assert "m='16'" in ddl and "ef_construction='64'" in ddl
        assert rows == (3 if table == "image_embeddings" else 1)
    values = run_async(_cnn_values(db))
    # half precision: about three significant digits
    assert values == pytest.approx([i / 7 for i in (1, 2, 3)], abs=1e-3)
    # fresh indexes: the churn counters start over
    assert run_async(_churn(db)) == [
        ("image_clip_embeddings", 0, True),
        ("image_embeddings", 0, True),
    ]

    run_async(asyncio.to_thread(command.downgrade, config, BEFORE))
    state = run_async(_state(db))
    assert state["image_embeddings"][0] == "vector(1024)"
    assert "vector_cosine_ops" in state["image_embeddings"][1]
    assert state["image_clip_embeddings"][2] == 1
