"""``/api/status`` against the test database."""

from pathlib import Path

import httpx2

from yamm.apps.thumbnail_viewer import api as tv_api
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.apps.upscaler import UpscalerSettings
from yamm.backup import BackupSettings
from yamm.shared.database import DatabaseSettings


async def test_status_lists_all_checks(test_database: DatabaseSettings, tmp_path: Path) -> None:
    app = tv_api.create_app(
        ThumbnailViewerSettings(
            database=test_database,
            roots=(tmp_path,),
            cache_dir=tmp_path / "cache",
            trash_dir=tmp_path / "trash",
            upscaler=UpscalerSettings(output_dir=tmp_path / "up"),
            backup=BackupSettings(),
        )
    )
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://t") as client:
        answer = await client.get("/api/status")
        assert answer.status_code == 200, answer.text
        status = answer.json()
        checks = {c["key"]: c for c in status["checks"]}
        assert list(checks) == [
            "database",
            "backup",
            "maintenance",
            "agent",
            "jobs",
            "watch",
            "files",
            "disk_cache",
            "disk_trash",
            "disk_backup",
        ]
        assert checks["database"]["level"] == "ok" and "Schema" in checks["database"]["detail"]
        assert checks["agent"]["level"] == "off"  # no AgentUrl
        assert checks["watch"]["level"] == "off"
        assert checks["maintenance"]["level"] == "off"  # no schedule in apps built in tests
        assert status["level"] in {"ok", "warn", "error"} and status["version"]
        await app.state.yamm.jobs.wait_idle()
