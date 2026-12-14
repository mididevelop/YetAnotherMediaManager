"""Tests of the file helpers."""

import threading
from pathlib import Path

import pytest

from yamm.shared import files
from yamm.shared.files import file_sizes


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
