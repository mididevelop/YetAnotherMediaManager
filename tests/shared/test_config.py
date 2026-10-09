from pathlib import Path

import pytest

from yamm.shared.config import ConfigError, load_config, parse_apache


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


def test_variables_in_values(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", "/home/me")
    monkeypatch.setenv("EMPTY", "")
    monkeypatch.delenv("BILDER", raising=False)
    (tmp_path / "yamm.json").write_text(
        '{"Media": {"Root": ["${HOME}/Bilder", "${BILDER:-${HOME}/Fotos}"]},'
        ' "A": {"B": "${EMPTY:-leer}", "C": "pa$$w$${ort}", "D": 3}}'
    )
    cfg = load_config(tmp_path / "yamm.json")
    assert cfg["Media"]["Root"] == ["/home/me/Bilder", "/home/me/Fotos"]
    assert cfg["A"] == {"B": "leer", "C": "pa$$w${ort}", "D": 3}

    (tmp_path / "yamm.conf").write_text("<Media>\n    Root ${HOME}/Bilder\n</Media>\n")
    assert load_config(tmp_path / "yamm.conf")["Media"]["Root"] == "/home/me/Bilder"


def test_unset_variable_names_the_key(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NOPE", raising=False)
    (tmp_path / "yamm.json").write_text('{"Media": {"Root": ["${NOPE}/x"]}}')
    with pytest.raises(ConfigError, match=r"Media.Root\[0\]: environment variable NOPE"):
        load_config(tmp_path / "yamm.json")
    (tmp_path / "yamm.json").write_text('{"A": "${NOPE"}')
    with pytest.raises(ConfigError, match="unclosed"):
        load_config(tmp_path / "yamm.json")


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
    from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
    from yamm.shared.config import PROJECT_ROOT, resolve_path

    monkeypatch.chdir(tmp_path)
    thumbs = ThumbnailViewerSettings()
    paths = [
        thumbs.cache_dir,
        thumbs.upscaler.output_dir,
        thumbs.darktable.library,
        thumbs.darktable.snapshot_dir,
        thumbs.trash_dir,
    ]
    assert all(p.is_relative_to(PROJECT_ROOT) for p in paths)
    assert resolve_path({}, "var/x") == PROJECT_ROOT / "var/x"


def test_environment_overrides_config_values(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from yamm.shared.config import apply_env_overrides, load_config

    conf = tmp_path / "yamm.conf"
    conf.write_text("LogLevel INFO\n<Database>\n    Url postgresql://localhost/yamm\n</Database>\n")
    monkeypatch.setenv("YAMM__database__URL", "postgresql://postgres/yamm")
    monkeypatch.setenv("YAMM__Backup__Container", "")
    monkeypatch.setenv("YAMM__LogLevel", "DEBUG")
    config = load_config(conf)
    assert config["Database"] == {"Url": "postgresql://postgres/yamm"}  # existing key kept
    assert config["Backup"] == {"Container": ""} and config["LogLevel"] == "DEBUG"
    assert apply_env_overrides({"A": "x"}, {"YAMM__A__B": "1"}) == {"A": {"B": "1"}}


def test_json_config_is_found_and_wins(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    from yamm.shared.config import config_path, load_default_config

    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "yamm.json").write_text('{"Media": {"Root": ["~/a", "/b"]}}')
    sub = tmp_path / "src"
    sub.mkdir()
    monkeypatch.delenv("YAMM_CONFIG", raising=False)
    monkeypatch.chdir(sub)
    assert config_path() == tmp_path / "config" / "yamm.json"
    assert load_default_config()["Media"]["Root"] == ["~/a", "/b"]

    (tmp_path / "config" / "yamm.conf").write_text("LogLevel DEBUG\n")
    with caplog.at_level("WARNING", logger="yamm.config"):
        assert config_path() == tmp_path / "config" / "yamm.json"
    assert "yamm.json" in caplog.text and "yamm.conf" in caplog.text


def test_yamm_config_may_name_a_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from yamm.shared.config import config_path

    monkeypatch.setenv("YAMM_CONFIG", str(tmp_path))
    assert config_path() == tmp_path / "yamm.conf"  # neither exists: the classic name
    (tmp_path / "yamm.conf").write_text("LogLevel INFO\n")
    assert config_path() == tmp_path / "yamm.conf"
    (tmp_path / "yamm.json").write_text("{}")
    assert config_path() == tmp_path / "yamm.json"
