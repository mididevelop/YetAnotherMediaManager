"""``yamm-initdb`` on a catalog migrated by a newer YAMM: a clear message, no traceback."""

import re
from pathlib import Path

import pytest
from sqlalchemy import text

from tests.db import recreate_database, run_async, with_database
from yamm import __version__, initdb
from yamm.shared.database import DatabaseSettings, create_engine

DB = "yamm_initdb_test"


async def _set_revision(db: DatabaseSettings, revision: str) -> None:
    engine = create_engine(db)
    try:
        async with engine.begin() as conn:
            await conn.execute(text("UPDATE alembic_version SET version_num = :r"), {"r": revision})
    finally:
        await engine.dispose()


def test_newer_schema_is_named_with_this_version(
    test_database: DatabaseSettings, tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    db = run_async(recreate_database(with_database(test_database.url, DB)))
    run_async(initdb.create_schema(db))  # an up-to-date catalog migrates without a word
    run_async(_set_revision(db, "ffffffffffff"))

    with pytest.raises(
        initdb.NewerSchemaError, match=re.escape(f"newer YAMM than this one ({__version__})")
    ):
        run_async(initdb.create_schema(db))

    conf = tmp_path / "yamm.conf"
    conf.write_text(f"<Database>\n    Url {db.url}\n</Database>\n")
    with pytest.raises(SystemExit, match="docker compose --profile app pull yamm"):
        initdb.main(["-c", str(conf)])  # the default catalog first: it fails
    assert f"YAMM {__version__}: migrating the catalogs" in capfd.readouterr().err
