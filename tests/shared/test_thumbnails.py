"""Thumbnails of intact, truncated and unreadable files; validity and cache layout."""

import os
from pathlib import Path

import pytest
from PIL import Image, ImageFile, UnidentifiedImageError

from yamm.shared.thumbnails import (
    ensure_thumbnail,
    file_thumbnail_path,
    get_thumbnail,
    prune_file_thumbnails,
    remove_legacy_thumbnails,
    tolerant_decoding,
    upright_marker,
)


def truncated_jpeg(path: Path) -> Path:
    """Write a JPEG whose last third is missing (as after an aborted copy)."""
    Image.effect_noise((160, 120), 64).convert("RGB").save(path, quality=95)
    data = path.read_bytes()
    path.write_bytes(data[: len(data) * 2 // 3])
    return path


def turned_jpeg(path: Path, size: tuple[int, int] = (80, 40), orientation: int = 6) -> Path:
    """Write a JPEG stored lying on its side, as cameras save portrait photos."""
    exif = Image.Exif()
    exif[0x0112] = orientation
    Image.new("RGB", size, "green").save(path, exif=exif)
    return path


def test_thumbnail_is_turned_upright(tmp_path: Path) -> None:
    for orientation, expected in [(6, (16, 32)), (8, (16, 32)), (3, (32, 16)), (1, (32, 16))]:
        image = turned_jpeg(tmp_path / f"o{orientation}.jpg", orientation=orientation)
        thumb = ensure_thumbnail(image, tmp_path / "cache" / f"o{orientation}.webp", (32, 32))
        with Image.open(thumb.path) as img:
            assert img.size == expected, orientation


def test_old_folder_view_thumbnails_of_turned_images_are_dropped_once(tmp_path: Path) -> None:
    cache = tmp_path / "cache"
    turned = turned_jpeg(tmp_path / "portrait.jpg")
    upright = tmp_path / "landscape.jpg"
    Image.new("RGB", (80, 40)).save(upright)
    thumbs = [get_thumbnail(turned, cache, (32, 32)), get_thumbnail(upright, cache, (32, 32))]

    assert prune_file_thumbnails(cache) == 0  # only vanished files count as removed
    assert not thumbs[0].exists() and thumbs[1].exists()
    assert upright_marker(cache, "_folders").exists()

    get_thumbnail(turned, cache, (32, 32))
    prune_file_thumbnails(cache)  # done once: the new thumbnail stays
    assert thumbs[0].exists()


def test_intact_file(tmp_path: Path) -> None:
    image = tmp_path / "ok.jpg"
    Image.new("RGB", (80, 60), "red").save(image)
    target = tmp_path / "cache" / "ok_32.webp"
    thumb = ensure_thumbnail(image, target, (32, 32))
    assert (thumb.path, thumb.created, thumb.truncated) == (target, True, False)
    # the thumbnail carries the image's modification time: it is current
    assert target.stat().st_mtime_ns == image.stat().st_mtime_ns
    assert ensure_thumbnail(image, target, (32, 32)).created is False


def test_a_changed_file_is_rendered_again_in_place(tmp_path: Path) -> None:
    image = tmp_path / "pic.jpg"
    Image.new("RGB", (80, 60), "red").save(image)
    target = tmp_path / "cache" / "pic_32.webp"
    ensure_thumbnail(image, target, (32, 32))

    # replaced by an *older* copy (e.g. restored with cp -p): still a different version
    Image.new("RGB", (80, 60), "blue").save(image)
    os.utime(image, ns=(1_000_000_000, 1_000_000_000))
    assert ensure_thumbnail(image, target, (32, 32)).created is True
    with Image.open(target) as img:
        assert img.convert("RGB").getpixel((5, 5))[2] > 200  # blue now
    assert [p.name for p in target.parent.iterdir()] == ["pic_32.webp"]  # no second file


def test_truncated_file_gets_a_thumbnail_and_is_reported(tmp_path: Path) -> None:
    image = truncated_jpeg(tmp_path / "cut.jpg")
    with pytest.raises(OSError, match="truncated"), Image.open(image) as img:
        img.load()  # strict Pillow refuses it

    target = tmp_path / "cache" / "cut_64.webp"
    thumb = ensure_thumbnail(image, target, (64, 64))
    assert (thumb.created, thumb.truncated) == (True, True)
    with Image.open(thumb.path) as img:
        assert img.size == (64, 48)
    # current: not decoded again, so nothing is known about the file
    assert ensure_thumbnail(image, target, (64, 64)).truncated is False
    assert ImageFile.LOAD_TRUNCATED_IMAGES is False  # the global flag is reset


def test_unreadable_file_raises_and_drops_an_old_thumbnail(tmp_path: Path) -> None:
    image = tmp_path / "pic.jpg"
    Image.new("RGB", (80, 60), "red").save(image)
    target = tmp_path / "cache" / "pic_32.webp"
    ensure_thumbnail(image, target, (32, 32))

    image.write_bytes(b"not an image at all")
    with pytest.raises(UnidentifiedImageError):
        ensure_thumbnail(image, target, (32, 32))
    assert not list((tmp_path / "cache").iterdir())  # old thumbnail gone, no leftovers


def test_tolerant_decoding_is_scoped(tmp_path: Path) -> None:
    image = truncated_jpeg(tmp_path / "cut.jpg")
    with tolerant_decoding(), Image.open(image) as img:
        img.load()
    assert ImageFile.LOAD_TRUNCATED_IMAGES is False


def test_folder_view_thumbnails_mirror_the_path_and_are_pruned(tmp_path: Path) -> None:
    cache = tmp_path / "cache"
    pics = tmp_path / "pics"
    pics.mkdir()
    for name in ("a.jpg", "b.jpg"):
        Image.new("RGB", (40, 30)).save(pics / name)
    thumb = get_thumbnail(pics / "a.jpg", cache, (256, 256))
    assert thumb == file_thumbnail_path(cache, pics / "a.jpg", 256)
    assert thumb == cache / "_folders" / Path(*pics.parts[1:]) / "a.jpg_256.webp"
    get_thumbnail(pics / "b.jpg", cache, (512, 512))

    (pics / "b.jpg").unlink()
    assert prune_file_thumbnails(cache) == 1
    assert thumb.exists() and not file_thumbnail_path(cache, pics / "b.jpg", 512).exists()
    (pics / "a.jpg").unlink()
    assert prune_file_thumbnails(cache) == 1
    assert list((cache / "_folders").iterdir()) == []  # empty folders go too


def test_remove_legacy_thumbnails(tmp_path: Path) -> None:
    (tmp_path / "yamm").mkdir()
    (tmp_path / "03ad4168.webp").write_bytes(b"x")
    (tmp_path / "03ad4168.webp.1.2.tmp").write_bytes(b"x")
    assert remove_legacy_thumbnails(tmp_path) == 2
    assert [p.name for p in tmp_path.iterdir()] == ["yamm"]  # catalog folders stay
