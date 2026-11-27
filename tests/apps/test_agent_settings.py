"""Tests for the upscale agent's settings and upload names (no server)."""

import pytest

from yamm.apps.upscaler.agent import safe_name
from yamm.apps.upscaler.settings import UpscalerSettings


def test_settings_read_agent_url_and_token() -> None:
    settings = UpscalerSettings.from_config(
        {"Upscaler": {"AgentUrl": "http://pc:8010", "AgentToken": "geheim", "AgentPort": 1}}
    )
    assert settings.agent is not None
    assert (settings.agent.url, settings.agent.token) == ("http://pc:8010", "geheim")
    assert "geheim" not in repr(settings) and "geheim" not in repr(settings.agent)
    assert "AgentPort" not in settings.section and "AgentToken" not in settings.section


def test_settings_ignore_the_obsolete_path_map() -> None:
    settings = UpscalerSettings.from_config({"Upscaler": {"AgentPathMap": {"/a": "/b"}}})
    assert settings.agent is None and "AgentPathMap" not in settings.section


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("bild.jpg", "bild.jpg"),
        ("/srv/bilder/a b.png", "a b.png"),
        ("C:\\Users\\x\\bild.webp", "bild.webp"),
        ('wer?:*"<>|.jpg', "wer_______.jpg"),
        ("..", "input"),
        ("", "input"),
        ("Bäume.jpg", "Bäume.jpg"),
    ],
)
def test_safe_name(name: str, expected: str) -> None:
    assert safe_name(name) == expected
