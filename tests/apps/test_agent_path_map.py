"""Tests for the path translation to the upscale agent."""

import pytest

from yamm.apps.upscaler.remote import map_path
from yamm.apps.upscaler.settings import UpscalerSettings
from yamm.shared.config import ConfigError

PATH_MAP = (("/mnt/d/media", "/srv/bilder"), ("/mnt/d/media/neu", "/srv/neu"))


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("/mnt/d/media/a/b.jpg", "/srv/bilder/a/b.jpg"),
        ("/mnt/d/media/neu/x.png", "/srv/neu/x.png"),  # longest prefix wins
        ("/mnt/d/media", "/srv/bilder"),
        ("/mnt/d/media2/a.jpg", "/mnt/d/media2/a.jpg"),  # whole folder names only
        ("/other/a.jpg", "/other/a.jpg"),
    ],
)
def test_map_path(path: str, expected: str) -> None:
    assert map_path(path, PATH_MAP) == expected


def test_settings_read_agent_path_map() -> None:
    config = {
        "Upscaler": {"AgentUrl": "http://pc:8010", "AgentPathMap": {"/a": "/b/"}},
    }
    settings = UpscalerSettings.from_config(config)
    assert settings.agent is not None
    assert settings.agent.path_map == (("/a", "/b/"),)
    assert map_path("/a/x.jpg", settings.agent.path_map) == "/b/x.jpg"


def test_settings_reject_invalid_path_map() -> None:
    with pytest.raises(ConfigError):
        UpscalerSettings.from_config({"Upscaler": {"AgentPathMap": "/a=/b"}})
