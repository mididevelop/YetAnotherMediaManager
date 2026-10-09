"""``yamm-setup``: config files from the neutral templates in ``setup/``."""

import shutil
from pathlib import Path

import pytest

from yamm.setup_cli import WSLENV_HINT, install, merge
from yamm.shared.config import PROJECT_ROOT, load_config


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """A project folder holding a copy of the templates."""
    root = tmp_path / "project"
    shutil.copytree(PROJECT_ROOT / "setup", root / "setup")
    return root


def test_merge_sections_recursively() -> None:
    base = {"A": {"x": 1, "y": 2}, "B": [1], "C": 1}
    assert merge(base, {"A": {"y": 3}, "B": [2]}) == {"A": {"x": 1, "y": 3}, "B": [2], "C": 1}
    assert base["A"] == {"x": 1, "y": 2}  # not changed


def test_linux(project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = tmp_path / "home"
    (home / "Bilder").mkdir(parents=True)
    result = install("linux", project, environ={"HOME": str(home)}, uid=1234, gid=1235)
    assert sorted(p.name for p in result.written) == [
        ".env",
        "docker-compose.override.yml",
        "yamm.json",
    ]
    assert result.warnings == []
    assert (project / "var").is_dir() and (project / "darktable").is_dir()
    env = (project / ".env").read_text()
    assert "YAMM_UID=1234\n" in env and "YAMM_GID=1235\n" in env

    # the written config keeps the variables; they resolve when it is loaded
    text = (project / "config" / "yamm.json").read_text()
    assert "${HOME}/Bilder" in text and str(home) not in text
    monkeypatch.setenv("HOME", str(home))
    config = load_config(project / "config" / "yamm.json")
    assert config["Media"]["Root"] == [f"{home}/Bilder"]
    assert config["Darktable"]["Library"] == f"{home}/.config/darktable/library.db"
    assert config["Backup"]["Container"] == "yamm-postgres"  # from common/
    assert config["Upscaler"]["AgentHost"] == "172.17.0.1"  # from linux/


def test_existing_files_are_kept_unless_forced(project: Path, tmp_path: Path) -> None:
    environ = {"HOME": str(tmp_path)}
    (project / "config").mkdir()
    (project / "config" / "yamm.json").write_text('{"mine": true}')
    result = install("linux", project, environ=environ)
    assert [p.name for p in result.kept] == ["yamm.json"]
    assert (project / "config" / "yamm.json").read_text() == '{"mine": true}'

    result = install("linux", project, environ=environ, force=True)
    assert len(result.written) == 3
    assert (project / "config" / "yamm.json.bak").read_text() == '{"mine": true}'
    assert "${HOME}" in (project / "config" / "yamm.json").read_text()


def test_windows_wsl_needs_userprofile(project: Path, tmp_path: Path) -> None:
    result = install("windows-wsl", project, environ={"HOME": str(tmp_path)})
    assert any(WSLENV_HINT in w for w in result.warnings)
    assert any("USERPROFILE is not set" in w for w in result.warnings)

    profile = tmp_path / "Users" / "me"
    for folder in ("Pictures", "AppData/Local/darktable"):
        (profile / folder).mkdir(parents=True)
    again = install("windows-wsl", project, environ={"USERPROFILE": str(profile)}, force=True)
    assert again.warnings == []


def test_missing_mounted_folders_are_named(project: Path, tmp_path: Path) -> None:
    result = install("linux", project, environ={"HOME": str(tmp_path / "nobody")})
    assert result.warnings == [
        f"mounted folder {tmp_path}/nobody/Bilder does not exist: create it or change "
        "docker-compose.override.yml (Docker would create it as root)"
    ]


def test_unknown_platform(project: Path) -> None:
    with pytest.raises(ValueError, match="unknown platform"):
        install("macos", project)
