import pytest
from fastapi.testclient import TestClient

from tests.db import UNUSED_DATABASE
from yamm.apps.thumbnail_viewer.api import create_app
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings


def test_health() -> None:
    app = create_app(ThumbnailViewerSettings(database=UNUSED_DATABASE))
    assert TestClient(app).get("/api/health").json() == {"status": "ok"}


def test_index_html_is_revalidated_but_bundles_may_be_cached() -> None:
    from yamm.apps.thumbnail_viewer.api import FRONTEND_DIST

    if not (FRONTEND_DIST / "index.html").is_file():
        pytest.skip("frontend not built")
    client = TestClient(create_app(ThumbnailViewerSettings(database=UNUSED_DATABASE)))
    index = client.get("/")
    assert index.status_code == 200 and index.headers["cache-control"] == "no-cache"
    bundle = next(p for p in index.text.split('"') if p.startswith("/assets/"))
    assert "cache-control" not in client.get(bundle).headers
