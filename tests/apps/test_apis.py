from fastapi.testclient import TestClient

from tests.db import UNUSED_DATABASE
from yamm.apps.thumbnail_viewer.api import create_app
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings


def test_health() -> None:
    app = create_app(ThumbnailViewerSettings(database=UNUSED_DATABASE))
    assert TestClient(app).get("/api/health").json() == {"status": "ok"}
