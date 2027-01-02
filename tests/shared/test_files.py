"""Tests of the file helpers."""

import os
import threading
from pathlib import Path

import pytest

from yamm.shared import files
from yamm.shared.files import file_sizes, file_times


def test_file_sizes_leaves_out_missing_files(tmp_path: Path) -> None:
    """Every existing file gets its own size; a missing one and a repeated one do no harm."""
    paths = [tmp_path / f"{n}.jpg" for n in range(30)]
    for n, path in enumerate(paths):
        path.write_bytes(b"x" * n)
    missing = tmp_path / "missing.jpg"

    sizes = file_sizes([*paths, missing, paths[3]])

    assert sizes == {path: n for n, path in enumerate(paths)}


def test_file_sizes_of_few_paths(tmp_path: Path) -> None:
    """No path and a single one work as well."""
    path = tmp_path / "a.jpg"
    path.write_bytes(b"abc")

    assert file_sizes([]) == {}
    assert file_sizes([path]) == {path: 3}
    assert file_sizes([tmp_path / "missing.jpg"]) == {}


def test_file_sizes_asks_in_parallel(monkeypatch: pytest.MonkeyPatch) -> None:
    """Several files are asked for at once: each waits here until the others are, too."""
    together = threading.Barrier(4, timeout=10)

    def size(path: Path) -> int:
        together.wait()
        return len(path.name)

    monkeypatch.setattr(files, "_file_size", size)

    assert file_sizes(Path(name) for name in ("a", "bb", "ccc", "dddd")) == {
        Path("a"): 1,
        Path("bb"): 2,
        Path("ccc"): 3,
        Path("dddd"): 4,
    }


def test_file_times_of_existing_files(tmp_path: Path) -> None:
    """Folders and missing files are left out; the order of the paths stays."""
    paths = [tmp_path / name for name in ("b.jpg", "a.jpg")]
    for n, path in enumerate(paths):
        path.touch()
        os.utime(path, (1000 + n, 1000 + n))

    found = file_times([paths[0], tmp_path, tmp_path / "missing.jpg", paths[1], paths[0]])

    assert list(found.items()) == [(paths[0], 1000), (paths[1], 1001)]
    assert file_times([]) == {}


def test_file_times_asks_in_parallel(monkeypatch: pytest.MonkeyPatch) -> None:
    """Several files are asked for at once: each waits here until the others are, too."""
    together = threading.Barrier(4, timeout=10)

    def time(_path: Path) -> float:
        together.wait()
        return 1.0

    monkeypatch.setattr(files, "_file_time", time)
    assert len(file_times(Path(name) for name in "abcd")) == 4


def test_file_times_can_be_stopped(monkeypatch: pytest.MonkeyPatch) -> None:
    """A cancelled job does not ask for the rest of its files."""
    asked: list[Path] = []
    monkeypatch.setattr(files, "_STAT_CHUNK", 2)
    monkeypatch.setattr(files, "_file_time", lambda path: asked.append(path) or 1.0)

    def check() -> None:
        if asked:
            raise InterruptedError

    with pytest.raises(InterruptedError):
        file_times([Path(name) for name in "abcdef"], check)
    assert len(asked) == 2
