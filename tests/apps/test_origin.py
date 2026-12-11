"""Changing requests of other web sites are refused (CSRF)."""

import pytest
from fastapi.testclient import TestClient

from tests.db import UNUSED_DATABASE
from yamm.apps.thumbnail_viewer.api import create_app
from yamm.apps.thumbnail_viewer.origin import own_origin
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings

HOST = {"host": "127.0.0.1:8001"}


@pytest.mark.parametrize(
    ("method", "headers", "allowed"),
    [
        ("GET", {"sec-fetch-site": "cross-site"}, True),  # reading changes nothing
        ("POST", {"sec-fetch-site": "same-origin"}, True),
        ("POST", {"sec-fetch-site": "none"}, True),
        ("POST", {"sec-fetch-site": "cross-site"}, False),
        ("DELETE", {"sec-fetch-site": "same-site"}, False),  # another port of localhost
        ("POST", {**HOST, "origin": "http://127.0.0.1:8001"}, True),
        ("PATCH", {**HOST, "origin": "http://evil.example"}, False),
        ("POST", {**HOST, "origin": "http://127.0.0.1:9999"}, False),
        ("POST", {**HOST, "origin": "null"}, False),  # sandboxed page or file://
        ("POST", HOST, True),  # no browser: CLI, scripts
        ("POST", {}, True),
    ],
)
def test_own_origin(method: str, headers: dict[str, str], allowed: bool) -> None:
    assert own_origin(method, headers) is allowed


@pytest.mark.parametrize("password", [None, "geheim"])
def test_cross_site_post_is_refused(password: str | None) -> None:
    app = create_app(ThumbnailViewerSettings(database=UNUSED_DATABASE, password=password))
    client = TestClient(app)
    auth = ("yamm", "geheim") if password else None

    refused = client.post("/api/health", headers={"Sec-Fetch-Site": "cross-site"}, auth=auth)
    assert refused.status_code == 403
    refused = client.post("/api/health", headers={"Origin": "http://evil.example"}, auth=auth)
    assert refused.status_code == 403

    # through the check: /api/health only knows GET
    own = client.post("/api/health", headers={"Sec-Fetch-Site": "same-origin"}, auth=auth)
    assert own.status_code == 405
    assert client.post("/api/health", auth=auth).status_code == 405
    assert client.get("/api/health", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 200
