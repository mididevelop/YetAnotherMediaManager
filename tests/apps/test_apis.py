from fastapi import FastAPI
from fastapi.testclient import TestClient

from tests.db import UNUSED_DATABASE
from yamm.apps.duplicate_viewer.api import create_app as duplicates_app
from yamm.apps.duplicate_viewer.settings import DuplicateViewerSettings
from yamm.apps.thumbnail_viewer.api import create_app as thumbnails_app
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings


def _health(app: FastAPI) -> object:
    return TestClient(app).get("/api/health").json()


def test_health() -> None:
    assert _health(thumbnails_app(ThumbnailViewerSettings(database=UNUSED_DATABASE))) == {
        "status": "ok"
    }
    assert _health(duplicates_app(DuplicateViewerSettings(database=UNUSED_DATABASE))) == {
        "status": "ok"
    }
