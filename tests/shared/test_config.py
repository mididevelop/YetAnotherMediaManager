from pathlib import Path

import pytest

from yamm.shared.config import ConfigError, load_config, parse_apache

CONFIG_DIR = Path(__file__).parents[2] / "config"


def test_parse_apache_sections_and_repeats() -> None:
    cfg = parse_apache(
        """
        # comment
        Name   "my library"
        Path   /a
        Path   /b
        <Outer>
            Key value
            <Inner>
                Deep 1
            </Inner>
        </Outer>
        """
    )
    assert cfg["Name"] == "my library"
    assert cfg["Path"] == ["/a", "/b"]
    assert cfg["Outer"]["Inner"]["Deep"] == "1"


def test_parse_apache_unclosed_section() -> None:
    with pytest.raises(ConfigError):
        parse_apache("<Open>\nKey v\n")


@pytest.mark.parametrize("name", ["yamm.example.conf", "yamm.example.json"])
def test_example_configs_load(name: str) -> None:
    cfg = load_config(CONFIG_DIR / name)
    assert "Database" in cfg and "Upscaler" in cfg
