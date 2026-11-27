"""Thumbnail folders of the catalogs: dropping images, pruning, deleted catalogs."""

from pathlib import Path

from yamm.apps.thumbnail_viewer.thumbnail_cache import (
    drop_thumbnails,
    prune_catalogs,
    prune_thumbnails,
    thumbnail_path,
)


def _touch(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x")
    return path


def test_layout_drop_and_prune(tmp_path: Path) -> None:
    assert thumbnail_path(tmp_path, "yamm_privat", 12345, 256) == (
        tmp_path / "yamm_privat" / "12" / "12345_256.webp"
    )
    a = [_touch(thumbnail_path(tmp_path, "yamm", 7, s)) for s in (256, 512)]
    b = _touch(thumbnail_path(tmp_path, "yamm", 1007, 256))
    rendering = _touch(tmp_path / "yamm" / "1" / "1007_256.webp.1.2.tmp")

    assert drop_thumbnails(tmp_path, "yamm", [7, 99]) == 2
    assert not any(p.exists() for p in a) and b.exists()

    assert prune_thumbnails(tmp_path, "yamm", {7}) == 1  # 1007 left the catalog
    assert not b.exists() and rendering.exists()  # a thumbnail being written stays


def test_prune_catalogs_only_touches_catalog_folders(tmp_path: Path) -> None:
    _touch(thumbnail_path(tmp_path, "yamm", 1, 256))
    _touch(thumbnail_path(tmp_path, "yamm_alt", 1, 256))  # catalog deleted meanwhile
    _touch(tmp_path / "_folders" / "pics" / "a.jpg_256.webp")
    _touch(tmp_path / "Notizen" / "liste.txt")  # not ours
    _touch(tmp_path / "other" / "x.txt")  # name fits, layout does not

    assert prune_catalogs(tmp_path, ["yamm"]) == ["yamm_alt"]
    assert sorted(p.name for p in tmp_path.iterdir()) == ["Notizen", "_folders", "other", "yamm"]


def test_prune_removes_the_playable_copies_of_older_versions(tmp_path: Path) -> None:
    kept = _touch(thumbnail_path(tmp_path, "yamm", 7, 256))
    copy = _touch(tmp_path / "yamm" / "0" / "7_play.mp4")
    assert prune_thumbnails(tmp_path, "yamm", {7}) == 1
    assert kept.exists() and not copy.exists()
