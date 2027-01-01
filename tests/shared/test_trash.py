"""The day folders of the trash: names, expiry, deleting for good (no database needed)."""

from datetime import date
from pathlib import Path

import pytest

from yamm.shared.trash import (
    TrashOptions,
    TrashProgress,
    TrashSettings,
    day_of,
    delete_day,
    expired,
    list_days,
    unsafe_reason,
)

TODAY = date(2027, 1, 1)


def _file(path: Path, size: int = 10) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    return path


def test_only_day_folders_count(tmp_path: Path) -> None:
    assert day_of("2026-12-01") == day_of("2026-12-01_3") == date(2026, 12, 1)
    for name in ("2026-13-01", "2026-12-01 Urlaub", "2026-12-01_", "20261201", "bilder", ""):
        assert day_of(name) is None, name

    _file(tmp_path / "2026-12-01_2" / "a" / "b.jpg", 5)
    _file(tmp_path / "2026-12-01" / "a.jpg", 7)
    _file(tmp_path / "2026-12-01" / "x" / "a.json", 3)
    _file(tmp_path / "keep" / "c.jpg")
    _file(tmp_path / "2026-12-05")  # a file
    (tmp_path / "2026-12-06").symlink_to(tmp_path / "keep")
    assert [(d.path.name, d.files, d.size) for d in list_days(tmp_path)] == [
        ("2026-12-01", 2, 10),
        ("2026-12-01_2", 1, 5),
    ]
    assert list_days(tmp_path / "missing") == []


def test_expired_after_the_days_kept(tmp_path: Path) -> None:
    for name in ("2026-12-01", "2026-12-02", "2027-01-01"):
        _file(tmp_path / name / "a.jpg")
    days = list_days(tmp_path)
    assert [d.age(TODAY) for d in days] == [31, 30, 0]
    assert [d.path.name for d in expired(days, 30, TODAY)] == ["2026-12-01"]


def test_deleting_a_day_never_follows_links(tmp_path: Path) -> None:
    outside = _file(tmp_path / "pictures" / "real.jpg")
    day = tmp_path / "trash" / "2026-12-01"
    _file(day / "home" / "a.jpg", 4)
    (day / "link.jpg").symlink_to(outside)
    (day / "folder").symlink_to(outside.parent)
    progress = TrashProgress()
    assert delete_day(day, progress)
    assert not day.exists() and outside.is_file()
    assert progress.done >= 2 and progress.freed >= 4 and not progress.errors

    linked = tmp_path / "trash" / "2026-12-02"
    linked.symlink_to(outside.parent)
    for refused in (linked, outside.parent):
        with pytest.raises(ValueError, match="no day folder"):
            delete_day(refused, TrashProgress())
    assert outside.is_file()


def test_stopping_and_files_that_stay(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    day = tmp_path / "2026-12-01"
    _file(day / "a.jpg")
    stuck = _file(day / "sub" / "b.jpg")

    def stop() -> None:
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        delete_day(day, TrashProgress(), stop)
    assert stuck.is_file() and (day / "a.jpg").is_file()

    unlink = Path.unlink

    def refuse(path: Path, missing_ok: bool = False) -> None:
        if path == stuck:
            raise PermissionError(13, "Permission denied")
        unlink(path, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", refuse)
    progress = TrashProgress()
    assert not delete_day(day, progress)
    assert stuck.is_file() and progress.done == 1
    assert progress.errors[0] == f"{stuck}: Permission denied"


def test_no_deleting_with_a_media_folder_in_the_trash(tmp_path: Path) -> None:
    trash = tmp_path / "trash"
    assert unsafe_reason(trash, (tmp_path, tmp_path / "pictures")) is None
    assert unsafe_reason(trash, (trash,)) is not None
    assert unsafe_reason(trash, (tmp_path / "x", trash / "pictures")) is not None


def test_options(tmp_path: Path) -> None:
    state = tmp_path / "trash.json"
    settings = TrashSettings.from_config({"Trash": {"StateFile": str(state)}})
    assert settings.options() == TrashOptions(auto=False, keep_days=30)  # off by default
    settings.save_options(TrashOptions(auto=True, keep_days=14))
    assert settings.options() == TrashOptions(auto=True, keep_days=14)
    for broken in ("{broken", '{"auto": true}', '{"auto": true, "keep_days": 0}', "[]"):
        state.write_text(broken)
        assert settings.options() == TrashOptions(auto=False, keep_days=30), broken
    configured = TrashSettings.from_config({"Trash": {"AutoDelete": "true", "KeepDays": "90"}})
    assert configured.defaults == TrashOptions(auto=True, keep_days=90)
    with pytest.raises(ValueError, match="KeepDays"):
        TrashSettings.from_config({"Trash": {"KeepDays": "0"}})
    assert TrashSettings().state_file is None  # apps built in tests: no schedule
