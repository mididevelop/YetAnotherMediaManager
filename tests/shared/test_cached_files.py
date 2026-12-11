"""Cached files are revalidated: ETag, 304 and a new ETag for a redrawn thumbnail."""

import os
from pathlib import Path

import pytest

from yamm.shared.cached_files import etag_matches, file_etag


@pytest.mark.parametrize(
    ("header", "matches"),
    [
        (None, False),
        ("", False),
        ('"a"', True),
        ('W/"a"', True),
        ('"b", "a"', True),
        ('"b"', False),
        ("*", True),
    ],
)
def test_etag_matches(header: str | None, matches: bool) -> None:
    assert etag_matches(header, '"a"') is matches


def test_redrawn_file_gets_a_new_etag(tmp_path: Path) -> None:
    """Drawn again with the same content and the image's mtime: still a new ETag."""
    target = tmp_path / "thumb.webp"
    target.write_bytes(b"old")
    os.utime(target, ns=(1_000, 1_000))
    before = file_etag(target.stat())

    tmp = tmp_path / "thumb.webp.tmp"
    tmp.write_bytes(b"new")  # same size
    os.utime(tmp, ns=(1_000, 1_000))  # same modification time
    tmp.replace(target)
    assert file_etag(target.stat()) != before
