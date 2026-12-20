"""Fixtures of the viewer's browser tests: one server per test module.

Each module gets its own media root and server; the server stops when the module
is done, so the next one can take the database's instance lock.
"""

from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from PIL import Image
from playwright.sync_api import Page

from tests.db import run_async
from tests.e2e.conftest import LiveServer, require_frontend
from tests.e2e.viewer.support import (
    FILES,
    allow_folder_split,
    catalog_data,
    reset_catalog,
)
from tests.fakes import FakeCaptioner, FakeEncoder, write_fake_upscayl, write_fake_video2x
from yamm.apps.darktable_manager.settings import DarktableSettings
from yamm.apps.thumbnail_viewer.api import FRONTEND_DIST, create_app
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.apps.upscaler import UpscalerSettings
from yamm.backup import BackupOptions, BackupSettings
from yamm.shared.database import DatabaseSettings


@pytest.fixture(scope="module")
def media_root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("media")
    for rel, (_, _, color) in FILES.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (120, 80), color).save(root / rel)
    return root


@pytest.fixture(scope="module")
def server(
    e2e_database: DatabaseSettings,
    live_server: Callable[[FastAPI], LiveServer],
    media_root: Path,
    tmp_path_factory: pytest.TempPathFactory,
) -> Iterator[LiveServer]:
    require_frontend(FRONTEND_DIST)
    tools = tmp_path_factory.mktemp("tools")
    backups = tmp_path_factory.mktemp("backups")
    settings = ThumbnailViewerSettings(
        roots=(media_root,),
        cache_dir=tmp_path_factory.mktemp("thumbs"),
        trash_dir=tmp_path_factory.mktemp("trash"),
        database=e2e_database,
        gifjoin=True,
        # never the real Darktable library (the import below is cancelled anyway)
        darktable=DarktableSettings(
            library=tools / "darktable" / "library-privat.db",
            data=tools / "darktable" / "data.db",
            snapshot_dir=tools / "snapshots",
        ),
        upscaler=UpscalerSettings(
            section={
                "Binary": str(write_fake_upscayl(tools)),
                "Video2xBinary": str(write_fake_video2x(tools)),
            },
            output_dir=tools / "upscaled",
        ),
        # no schedule: backups only on demand, into a temp folder
        backup=BackupSettings(
            defaults=BackupOptions(directory=backups / "default", interval_hours=0),
            state_file=backups / "backup.json",
        ),
    )
    # the catalog splits numbered folders and has a hotfolder (read when the server starts)
    run_async(allow_folder_split(e2e_database))
    # search texts are encoded by the fake: "red", "green", "blue" (see FakeEncoder)
    # the captioner names the dominant colour of an image (see FakeCaptioner)
    server = live_server(
        create_app(settings, encoder_factory=FakeEncoder, captioner_factory=FakeCaptioner)
    )
    yield server
    server.stop()


@pytest.fixture
def app(
    page: Page, server: LiveServer, e2e_database: DatabaseSettings, media_root: Path
) -> Iterator[Page]:
    """Open the viewer on a freshly synced catalog."""
    run_async(reset_catalog(e2e_database, catalog_data(media_root)))
    page.goto(server.url)
    # the filter starts at "genau 0 Sterne" (unrated only): the tests start with every image
    page.get_by_label("Vergleich der Sterne").select_option("ge")
    yield page
