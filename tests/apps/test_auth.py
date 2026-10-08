"""Optional password protection of the thumbnail viewer (HTTP Basic)."""

import base64

import pytest
from fastapi.testclient import TestClient

from tests.db import UNUSED_DATABASE
from yamm.apps.thumbnail_viewer.api import FRONTEND_DIST, create_app
from yamm.apps.thumbnail_viewer.auth import credentials_ok
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings


def _basic(user: str, password: str) -> str:
    return "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()


def test_credentials() -> None:
    assert credentials_ok(
        _basic("yamm", "geheim:mit:doppelpunkt"), "yamm", "geheim:mit:doppelpunkt"
    )
    assert credentials_ok(_basic("Yamm", "geheim"), "yamm", "geheim") is False
    assert credentials_ok(_basic("yamm", "falsch"), "yamm", "geheim") is False
    assert credentials_ok("Bearer abc", "yamm", "geheim") is False
    assert credentials_ok("Basic !!kein-base64!!", "yamm", "geheim") is False
    assert credentials_ok(None, "yamm", "geheim") is False


def test_password_protects_everything_but_health() -> None:
    app = create_app(ThumbnailViewerSettings(database=UNUSED_DATABASE, password="geheim"))
    client = TestClient(app)
    assert client.get("/api/health").json() == {"status": "ok"}  # container health check

    denied = client.get("/api/upscale/options")
    assert denied.status_code == 401
    assert denied.headers["www-authenticate"] == 'Basic realm="YAMM", charset="UTF-8"'
    wrong = client.get("/api/upscale/options", headers={"Authorization": _basic("yamm", "x")})
    assert wrong.status_code == 401
    ok = client.get("/api/upscale/options", headers={"Authorization": _basic("yamm", "geheim")})
    assert ok.status_code == 200
    if (FRONTEND_DIST / "index.html").is_file():
        assert client.get("/").status_code == 401  # the UI too


def test_no_password_no_login() -> None:
    client = TestClient(create_app(ThumbnailViewerSettings(database=UNUSED_DATABASE)))
    assert client.get("/api/upscale/options").status_code == 200


@pytest.mark.parametrize(
    ("section", "user", "password"),
    [
        ({}, "yamm", None),
        ({"User": "ich", "Password": "pw"}, "ich", "pw"),
        ({"Password": ""}, "yamm", None),
    ],
)
def test_settings(section: dict, user: str, password: str | None) -> None:
    settings = ThumbnailViewerSettings.from_config({"ThumbnailViewer": section})
    assert (settings.user, settings.password) == (user, password)
