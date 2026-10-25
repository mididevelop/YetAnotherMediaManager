"""Start of the thumbnail viewer: warnings about the media roots."""

import logging
from pathlib import Path
from types import SimpleNamespace

import pytest

from yamm.apps.thumbnail_viewer import lifecycle
from yamm.apps.thumbnail_viewer.lifecycle import missing_roots, warn_missing_roots


def test_missing_roots(tmp_path: Path) -> None:
    gone = tmp_path / "not-mounted"
    (tmp_path / "file.jpg").touch()
    assert missing_roots([tmp_path, gone, tmp_path / "file.jpg"]) == [gone, tmp_path / "file.jpg"]


async def test_warns_about_each_missing_root(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(lifecycle, "in_container", lambda: True)
    state = SimpleNamespace(settings=SimpleNamespace(roots=(tmp_path, tmp_path / "d")))
    with caplog.at_level(logging.WARNING, logger=lifecycle.__name__):
        await warn_missing_roots(state)  # type: ignore[arg-type]
    (message,) = [r.getMessage() for r in caplog.records]
    assert str(tmp_path / "d") in message
    assert "docker-compose.override.yml" in message
