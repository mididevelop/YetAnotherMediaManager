"""The release script (scripts/release.py): CHANGELOG rewrite, version bump, git flow."""

import datetime
import importlib.util
import subprocess
from pathlib import Path

import pytest

_SPEC = importlib.util.spec_from_file_location(
    "release", Path(__file__).parent.parent / "scripts" / "release.py"
)
assert _SPEC and _SPEC.loader
release = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(release)

BASE = "https://github.com/me/yamm"
CHANGELOG = f"""# Changelog

Intro.

## [Unreleased]

### Added

- Something new.

## [0.10.0] – 2026-10-24

Old summary.

### Fixed

- Old fix.

[Unreleased]: {BASE}/compare/v0.10.0...HEAD
[0.10.0]: {BASE}/compare/v0.9.0...v0.10.0
"""
DAY = datetime.date(2026, 11, 1)


@pytest.mark.parametrize(
    ("wanted", "expected"),
    [("patch", "0.10.1"), ("minor", "0.11.0"), ("major", "1.0.0"), ("0.12.0", "0.12.0"),
     ("v0.10.1", "0.10.1")],
)  # fmt: skip
def test_next_version(wanted, expected):
    assert release.next_version("0.10.0", wanted) == expected


@pytest.mark.parametrize("wanted", ["0.10.0", "0.9.9", "0.11", "eleven"])
def test_next_version_refuses_old_or_malformed_versions(wanted):
    with pytest.raises(release.ReleaseError):
        release.next_version("0.10.0", wanted)


def test_changelog_moves_unreleased_under_the_version():
    text = release.release_changelog(CHANGELOG, "0.11.0", DAY, "What it brings.")
    assert "## [Unreleased]\n\n## [0.11.0] – 2026-11-01\n\nWhat it brings.\n\n### Added\n" in text
    assert release.section(text, "Unreleased").strip() == ""
    assert "- Something new." in release.section(text, "0.11.0")
    assert "- Old fix." in release.section(text, "0.10.0")
    assert text.endswith(
        f"[Unreleased]: {BASE}/compare/v0.11.0...HEAD\n"
        f"[0.11.0]: {BASE}/compare/v0.10.0...v0.11.0\n"
        f"[0.10.0]: {BASE}/compare/v0.9.0...v0.10.0\n"
    )


def test_changelog_without_summary():
    text = release.release_changelog(CHANGELOG, "0.10.1", DAY, None)
    assert "## [0.10.1] – 2026-11-01\n\n### Added\n" in text


@pytest.mark.parametrize(
    ("changelog", "error"),
    [
        (CHANGELOG.replace("### Added\n\n- Something new.\n\n", ""), "empty"),
        (CHANGELOG.replace("## [Unreleased]", "## Unreleased"), "Unreleased.*section"),
        (CHANGELOG.replace("...HEAD", "...main"), "link"),
    ],
    ids=["empty", "no-section", "no-link"],
)
def test_changelog_refused(changelog, error):
    with pytest.raises(release.ReleaseError, match=error):
        release.release_changelog(changelog, "0.11.0", DAY, None)


@pytest.mark.parametrize("summary", ["x" * 91, "Two\nlines."], ids=["long", "two-lines"])
def test_changelog_refuses_a_long_summary(summary):
    with pytest.raises(release.ReleaseError, match="summary"):
        release.release_changelog(CHANGELOG, "0.11.0", DAY, summary)


def test_changelog_refuses_an_existing_version():
    with pytest.raises(release.ReleaseError, match="already"):
        release.release_changelog(CHANGELOG, "0.10.0", DAY, None)


def test_message_with_trailers():
    assert release.message("0.11.0", []) == "Release 0.11.0"
    assert release.message("0.11.0", ["Co-Authored-By: X <x@y>"]) == (
        "Release 0.11.0\n\nCo-Authored-By: X <x@y>"
    )


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout.strip()


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """A clone of a bare 'origin' on main with a tagged release and an Unreleased entry."""
    origin, work = tmp_path / "origin.git", tmp_path / "work"
    _git(tmp_path, "init", "--quiet", "--bare", "--initial-branch=main", str(origin))
    _git(tmp_path, "clone", "--quiet", str(origin), str(work))
    for key, value in [("user.name", "T"), ("user.email", "t@t"), ("commit.gpgsign", "false"),
                       ("tag.gpgsign", "false")]:  # fmt: skip
        _git(work, "config", key, value)
    (work / "CHANGELOG.md").write_text(CHANGELOG, encoding="utf-8")
    _git(work, "add", ".")
    _git(work, "commit", "--quiet", "-m", "start")
    _git(work, "tag", "-a", "v0.10.0", "-m", "Release 0.10.0")
    _git(work, "push", "--quiet", "origin", "main", "v0.10.0")
    monkeypatch.setattr(release, "ROOT", work)
    monkeypatch.setattr(release, "CHANGELOG", work / "CHANGELOG.md")
    return origin, work


def test_release_commits_tags_and_pushes(repo):
    origin, work = repo
    assert release.main(["minor", "-s", "Summary.", "--skip-ci", "--yes",
                         "--trailer", "Co-Authored-By: X <x@y>"]) == 0  # fmt: skip
    assert _git(origin, "log", "-1", "--format=%B", "main") == (
        "Release 0.11.0\n\nCo-Authored-By: X <x@y>"
    )
    assert _git(origin, "tag", "--list") == "v0.10.0\nv0.11.0"
    assert _git(origin, "cat-file", "-t", "v0.11.0") == "tag"  # annotated
    assert _git(origin, "rev-parse", "v0.11.0^{commit}") == _git(origin, "rev-parse", "main")
    assert "## [0.11.0] – " in (work / "CHANGELOG.md").read_text(encoding="utf-8")


def test_build_and_up_after_tagging(repo, monkeypatch):
    origin, _ = repo
    calls: list[tuple[tuple[str, ...], str, str]] = []

    def compose(*args: str, version: str) -> None:
        calls.append((args, version, _git(origin, "tag", "--list")))

    monkeypatch.setattr(release, "compose", compose)
    monkeypatch.setattr(release.shutil, "which", lambda name: f"/usr/bin/{name}")
    assert release.main(["minor", "--skip-ci", "--yes", "--up"]) == 0
    tags = "v0.10.0\nv0.11.0"  # built after the tag is pushed
    assert calls == [(("build", "yamm"), "0.11.0", tags), (("up", "-d", "yamm"), "0.11.0", tags)]


def test_build_refused_without_docker(repo, monkeypatch, capsys):
    origin, _ = repo
    monkeypatch.setattr(release.shutil, "which", lambda name: None)
    assert release.main(["minor", "--skip-ci", "--yes", "--build"]) == 1
    assert "--build needs Docker" in capsys.readouterr().err
    assert _git(origin, "tag", "--list") == "v0.10.0"


def test_failed_build_after_the_release(repo, monkeypatch, capsys):
    origin, _ = repo

    def compose(*args: str, version: str) -> None:
        raise release.ReleaseError("docker compose build failed")

    monkeypatch.setattr(release, "compose", compose)
    monkeypatch.setattr(release.shutil, "which", lambda name: f"/usr/bin/{name}")
    assert release.main(["patch", "--skip-ci", "--yes", "--build"]) == 1
    assert "the release itself is done" in capsys.readouterr().err
    assert _git(origin, "tag", "--list") == "v0.10.0\nv0.10.1"


def test_dry_run_changes_nothing(repo, capsys):
    origin, work = repo
    assert release.main(["patch", "--skip-ci", "--dry-run"]) == 0
    assert "0.10.0 -> 0.10.1" in capsys.readouterr().out
    assert _git(work, "status", "--porcelain") == ""
    assert _git(origin, "tag", "--list") == "v0.10.0"


def test_refuses_a_dirty_tree_and_unpushed_commits(repo, capsys):
    _, work = repo
    (work / "new.txt").write_text("x")
    assert release.main(["patch", "--skip-ci", "--yes"]) == 1
    assert "not clean" in capsys.readouterr().err
    _git(work, "add", ".")
    _git(work, "commit", "--quiet", "-m", "local")
    assert release.main(["patch", "--skip-ci", "--yes"]) == 1
    assert "differs from origin/main" in capsys.readouterr().err
    assert _git(work, "tag", "--list") == "v0.10.0"
