import pytest
from fastapi.testclient import TestClient

from yamm.apps.duplicate_viewer.api import create_app as duplicates_app
from yamm.apps.thumbnail_viewer.api import create_app as thumbnails_app


@pytest.mark.parametrize("factory", [thumbnails_app, duplicates_app])
def test_health(factory) -> None:
    assert TestClient(factory()).get("/api/health").json() == {"status": "ok"}
