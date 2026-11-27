"""``yamm-prompts-import`` honours the catalog type (no prompts in a photo catalog)."""

from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from sqlalchemy import text

from yamm.apps.prompt_manager.cli import _run
from yamm.shared.database import DatabaseSettings, create_engine


async def _set_kind(database: DatabaseSettings, kind: str) -> None:
    engine = create_engine(database)
    try:
        async with engine.begin() as conn:
            await conn.execute(text("UPDATE catalog_info SET kind = :k"), {"k": kind})
    finally:
        await engine.dispose()


@pytest.fixture
async def photo(test_database: DatabaseSettings) -> AsyncIterator[DatabaseSettings]:
    await _set_kind(test_database, "photo")
    yield test_database
    await _set_kind(test_database, "mixed")


async def test_refused_in_a_photo_catalog(
    photo: DatabaseSettings, tmp_path: Path, capsys: pytest.CaptureFixture
) -> None:
    with pytest.raises(SystemExit, match=r"\(Fotografie\) does not offer prompts.*--force"):
        await _run([tmp_path], False, photo)
    await _run([tmp_path], False, photo, force=True)
    assert "reading anyway (--force)" in capsys.readouterr().err
