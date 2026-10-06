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


def test_config_found_from_subdirectory_and_paths_resolved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from yamm.apps.darktable_manager.settings import DarktableSettings
    from yamm.shared.config import config_path, load_default_config

    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "yamm.conf").write_text(
        "<Darktable>\n    Library darktable/library-privat.db\n</Darktable>\n"
    )
    sub = tmp_path / "src" / "yamm" / "apps"
    sub.mkdir(parents=True)
    monkeypatch.delenv("YAMM_CONFIG", raising=False)
    monkeypatch.chdir(sub)

    assert config_path() == tmp_path / "config" / "yamm.conf"
    settings = DarktableSettings.from_config(load_default_config())
    assert settings.library == tmp_path / "darktable" / "library-privat.db"
    assert settings.data == tmp_path / "darktable" / "data.db"
    assert settings.snapshot_dir == tmp_path / "var" / "cache" / "darktable"


def test_yamm_config_env_wins(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from yamm.shared.config import config_path, load_config, resolve_path

    conf = tmp_path / "elsewhere.conf"
    conf.write_text("LogDir logs\n")
    monkeypatch.setenv("YAMM_CONFIG", str(conf))
    assert config_path() == conf
    config = load_config(conf)
    assert resolve_path(config, config["LogDir"]) == tmp_path / "logs"
    assert resolve_path(config, "/abs/x") == Path("/abs/x")


def test_defaults_do_not_depend_on_working_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from yamm.apps.duplicate_viewer.settings import DuplicateViewerSettings
    from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
    from yamm.shared.config import PROJECT_ROOT, resolve_path

    monkeypatch.chdir(tmp_path)
    thumbs, dups = ThumbnailViewerSettings(), DuplicateViewerSettings()
    paths = [
        thumbs.cache_dir,
        thumbs.upscaler.output_dir,
        thumbs.darktable.library,
        thumbs.darktable.snapshot_dir,
        dups.cache_dir,
        dups.trash_dir,
    ]
    assert all(p.is_relative_to(PROJECT_ROOT) for p in paths)
    assert resolve_path({}, "var/x") == PROJECT_ROOT / "var/x"


def test_links_between_the_apps() -> None:
    from yamm.apps.duplicate_viewer.settings import DuplicateViewerSettings
    from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
    from yamm.shared.links import AppLink

    config = {
        "DuplicateViewer": {"Port": "8102"},
        "ThumbnailViewer": {"Port": "8101", "DuplicateViewerUrl": "http://nas:8102/"},
    }
    thumbs = ThumbnailViewerSettings.from_config(config)
    assert thumbs.duplicate_viewer == AppLink(port=8102, url="http://nas:8102")
    assert DuplicateViewerSettings.from_config(config).thumbnail_viewer == AppLink(port=8101)
    assert ThumbnailViewerSettings.from_config({}).duplicate_viewer == AppLink(port=8002)
