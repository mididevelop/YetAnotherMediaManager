"""Thumbnails of intact, truncated and unreadable files."""

from pathlib import Path

import pytest
from PIL import Image, ImageFile, UnidentifiedImageError

from yamm.shared.thumbnails import ensure_thumbnail, tolerant_decoding


def truncated_jpeg(path: Path) -> Path:
    """Write a JPEG whose last third is missing (as after an aborted copy)."""
    Image.effect_noise((160, 120), 64).convert("RGB").save(path, quality=95)
    data = path.read_bytes()
    path.write_bytes(data[: len(data) * 2 // 3])
    return path


def test_intact_file(tmp_path: Path) -> None:
    image = tmp_path / "ok.jpg"
    Image.new("RGB", (80, 60), "red").save(image)
    thumb = ensure_thumbnail(image, tmp_path / "cache", (32, 32))
    assert (thumb.created, thumb.truncated) == (True, False)
    assert ensure_thumbnail(image, tmp_path / "cache", (32, 32)).created is False


def test_truncated_file_gets_a_thumbnail_and_is_reported(tmp_path: Path) -> None:
    image = truncated_jpeg(tmp_path / "cut.jpg")
    with pytest.raises(OSError, match="truncated"), Image.open(image) as img:
        img.load()  # strict Pillow refuses it

    thumb = ensure_thumbnail(image, tmp_path / "cache", (64, 64))
    assert (thumb.created, thumb.truncated) == (True, True)
    with Image.open(thumb.path) as img:
        assert img.size == (64, 48)
    # cached: not decoded again, so nothing is known about the file
    assert ensure_thumbnail(image, tmp_path / "cache", (64, 64)).truncated is False
    assert ImageFile.LOAD_TRUNCATED_IMAGES is False  # the global flag is reset


def test_unreadable_file_raises(tmp_path: Path) -> None:
    image = tmp_path / "junk.jpg"
    image.write_bytes(b"not an image at all")
    with pytest.raises(UnidentifiedImageError):
        ensure_thumbnail(image, tmp_path / "cache", (32, 32))
    assert not list((tmp_path / "cache").glob("*"))  # no half-written leftovers


def test_tolerant_decoding_is_scoped(tmp_path: Path) -> None:
    image = truncated_jpeg(tmp_path / "cut.jpg")
    with tolerant_decoding(), Image.open(image) as img:
        img.load()
    assert ImageFile.LOAD_TRUNCATED_IMAGES is False
