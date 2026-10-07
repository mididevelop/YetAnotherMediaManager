"""Only one YAMM server per database: the instance lock."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from yamm.apps.thumbnail_viewer.api import create_app
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.apps.upscaler import UpscalerSettings
from yamm.shared.database import DatabaseSettings, create_engine
from yamm.shared.instance import InstanceLockedError, lock_holder


def _app(db: DatabaseSettings, tmp_path: Path, name: str) -> object:
    return create_app(
        ThumbnailViewerSettings(
            database=db,
            cache_dir=tmp_path / name,
            upscaler=UpscalerSettings(output_dir=tmp_path / f"{name}-up"),
        )
    )


async def _holder(db: DatabaseSettings) -> str | None:
    engine = create_engine(db)
    try:
        return await lock_holder(engine)
    finally:
        await engine.dispose()


def test_a_second_server_on_the_same_database_does_not_start(
    test_database: DatabaseSettings, tmp_path: Path
) -> None:
    from tests.db import run_async

    assert run_async(_holder(test_database)) is None
    with TestClient(_app(test_database, tmp_path, "first")) as first:  # type: ignore[arg-type]
        assert first.get("/api/health").status_code == 200
        holder = run_async(_holder(test_database))
        assert holder is not None and holder.startswith("yamm-server ")

        second = TestClient(_app(test_database, tmp_path, "second"))  # type: ignore[arg-type]
        with pytest.raises(InstanceLockedError, match="already used by yamm-server"):
            second.__enter__()

    # released at shutdown: the next server starts
    assert run_async(_holder(test_database)) is None
    with TestClient(_app(test_database, tmp_path, "third")) as third:  # type: ignore[arg-type]
        assert third.get("/api/health").status_code == 200


async def test_preflight_explains_why_the_server_cannot_start(
    test_database: DatabaseSettings,
) -> None:
    from yamm.apps.thumbnail_viewer.lifecycle import preflight
    from yamm.shared.instance import InstanceLock

    assert await preflight(test_database) is None
    down = DatabaseSettings(url="postgresql+asyncpg://yamm:yamm@127.0.0.1:1/down_test")
    message = await preflight(down)
    assert message is not None and "not reachable at 127.0.0.1:1" in message
    assert "docker compose up -d" in message

    engine = create_engine(test_database)
    lock = InstanceLock(engine)
    await lock.acquire()
    try:
        message = await preflight(test_database)
        assert message is not None and "already used by yamm-server" in message
        assert await preflight(test_database, check_lock=False) is None
    finally:
        await lock.release()
        await engine.dispose()
