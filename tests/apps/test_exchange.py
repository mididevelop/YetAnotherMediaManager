"""Exchange archives without a database: packing, checking, placing and unpacking."""

import json
import os
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile, ZipInfo

import pytest

from yamm.apps.thumbnail_viewer.exchange import (
    FILES,
    MANIFEST,
    ExchangeError,
    ImportProgress,
    PackItem,
    _location,
    archive_name,
    common_root,
    member_path,
    plan_placement,
    prune_old,
    read_manifest,
    renamed,
    summarise,
    unpack,
    write_archive,
)
from yamm.apps.thumbnail_viewer.models import GPS_EXCHANGE, GPS_EXIF, GPS_USER, CatalogImage


def _file(path: Path, content: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def _archive(tmp_path: Path) -> Path:
    """Pack a.jpg (with XMP and prompt) and b.png of one folder, c.jpg of a sub-folder."""
    src = tmp_path / "src" / "ki"
    a = _file(src / "a.jpg", b"jpeg a")
    xmp = _file(src / "a.jpg.xmp", b"<xmp/>")
    prompt = _file(src / "a.json", b'{"prompt": "cat"}')
    b = _file(src / "b.png", b"png b")
    c = _file(src / "sub" / "c.jpg", b"jpeg c")
    os.utime(a, (1_700_000_000, 1_700_000_000))
    items = [
        PackItem({"filename": "a.jpg", "tags": ["Tier|Katze"]}, a, sidecars=(xmp, prompt)),
        PackItem({"filename": "b.png"}, b, sidecars=(prompt,)),
        PackItem({"filename": "c.jpg"}, c),
    ]
    target = tmp_path / "out.zip"
    progress = write_archive(items, target, catalog="privat")
    assert progress.images == 3 and progress.done == 5 and progress.archive == "out.zip"
    return target


def test_archive_holds_files_below_their_common_folder_and_the_manifest(tmp_path: Path) -> None:
    target = _archive(tmp_path)
    assert not (tmp_path / "out.zip.part").exists()
    with ZipFile(target) as zf:
        names = set(zf.namelist())
        assert names == {
            MANIFEST,
            "files/a.jpg",
            "files/a.jpg.xmp",
            "files/a.json",
            "files/b.png",
            "files/sub/c.jpg",
        }
        assert zf.getinfo("files/a.jpg").compress_type == ZIP_STORED
        assert zf.getinfo("files/a.jpg.xmp").compress_type == ZIP_DEFLATED
        manifest = read_manifest(zf)
    assert manifest["catalog"] == "privat" and manifest["count"] == 3
    first, second, third = manifest["images"]
    assert first["tags"] == ["Tier|Katze"]
    assert first["archive"]["file"] == "a.jpg"
    assert first["archive"]["sidecars"] == ["a.jpg.xmp", "a.json"]
    assert first["archive"]["size"] == 6 and len(first["archive"]["sha256"]) == 64
    assert second["archive"]["sidecars"] == ["a.json"]  # shared prompt: stored once
    assert third["archive"]["file"] == "sub/c.jpg"
    summary = summarise(target)
    assert (summary.images, summary.catalog) == (3, "privat")


def test_common_root_of_one_folder_is_that_folder(tmp_path: Path) -> None:
    assert common_root([tmp_path / "a" / "x.jpg", tmp_path / "a" / "y.jpg"]) == tmp_path / "a"
    with pytest.raises(ExchangeError):
        common_root([])


def test_a_cancelled_export_leaves_no_file(tmp_path: Path) -> None:
    a = _file(tmp_path / "a.jpg", b"x")

    def cancel() -> None:
        raise RuntimeError("cancelled")

    with pytest.raises(RuntimeError):
        write_archive([PackItem({}, a)], tmp_path / "out.zip", check=cancel)
    assert list(tmp_path.iterdir()) == [a]


@pytest.mark.parametrize(
    "name", ["", "/etc/passwd", "../x.jpg", "a/../../x.jpg", "a\\b.jpg", "C:/x.jpg", "a//b"]
)
def test_unsafe_member_names_are_refused(name: str) -> None:
    with pytest.raises(ExchangeError):
        member_path(name)


def test_other_zips_are_no_exchange_archives(tmp_path: Path) -> None:
    plain = tmp_path / "plain.zip"
    with ZipFile(plain, "w") as zf:
        zf.writestr("a.jpg", b"x")
    with pytest.raises(ExchangeError, match="Kein YAMM-Austauscharchiv"):
        summarise(plain)
    newer = tmp_path / "newer.zip"
    with ZipFile(newer, "w") as zf:
        zf.writestr(MANIFEST, json.dumps({"format": "yamm-exchange", "version": 99}))
    with pytest.raises(ExchangeError, match="Version 99"):
        summarise(newer)
    (tmp_path / "broken.zip").write_bytes(b"no zip")
    with pytest.raises(ExchangeError):
        summarise(tmp_path / "broken.zip")


def test_unpacking_into_an_empty_folder_writes_everything(tmp_path: Path) -> None:
    archive = _archive(tmp_path)
    target = tmp_path / "import" / "neu"
    with ZipFile(archive) as zf:
        plan = plan_placement(zf, read_manifest(zf), target)
        written = unpack(zf, plan, ImportProgress())
    assert {p.relative_to(target).as_posix() for p in written} == {
        "a.jpg",
        "a.jpg.xmp",
        "a.json",
        "b.png",
        "sub/c.jpg",
    }
    assert (target / "a.jpg").read_bytes() == b"jpeg a"
    assert abs((target / "a.jpg").stat().st_mtime - 1_700_000_000) <= 2  # zip: 2 s steps
    assert [p.file for p in plan.placed] == [
        target / "a.jpg",
        target / "b.png",
        target / "sub/c.jpg",
    ]


def test_the_same_file_is_used_and_another_one_makes_the_image_take_a_free_name(
    tmp_path: Path,
) -> None:
    archive = _archive(tmp_path)
    target = tmp_path / "import"
    _file(target / "a.jpg", b"another a")  # taken: a.jpg with its sidecars is renamed
    _file(target / "b.png", b"png b")  # the same file: used as it is
    with ZipFile(archive) as zf:
        plan = plan_placement(zf, read_manifest(zf), target)
        progress = ImportProgress()
        unpack(zf, plan, progress)
    first, second, _ = plan.placed
    assert first.file == target / "a-001.jpg" and first.renamed
    assert (target / "a-001.jpg").read_bytes() == b"jpeg a"
    assert (target / "a-001.jpg.xmp").is_file() and (target / "a-001.json").is_file()
    assert (target / "a.jpg").read_bytes() == b"another a"  # never overwritten
    assert second.file == target / "b.png" and not second.renamed
    assert progress.reused_files == 1


def test_a_failed_unpacking_removes_what_it_wrote(tmp_path: Path) -> None:
    archive = _archive(tmp_path)
    target = tmp_path / "import" / "neu"
    calls = 0

    def fail_late() -> None:
        nonlocal calls
        calls += 1
        if calls > 4:
            raise RuntimeError("cancelled")

    with ZipFile(archive) as zf:
        plan = plan_placement(zf, read_manifest(zf), target)
        with pytest.raises(RuntimeError):
            unpack(zf, plan, ImportProgress(), fail_late)
    assert not target.exists()


def test_archives_with_links_or_missing_members_are_refused(tmp_path: Path) -> None:
    manifest = {"format": "yamm-exchange", "version": 1, "images": []}
    manifest["images"] = [{"archive": {"file": "a.jpg", "sidecars": []}}]
    missing = tmp_path / "missing.zip"
    with ZipFile(missing, "w") as zf:
        zf.writestr(MANIFEST, json.dumps(manifest))
    link = tmp_path / "link.zip"
    with ZipFile(link, "w") as zf:
        zf.writestr(MANIFEST, json.dumps(manifest))
        info = ZipInfo(FILES + "a.jpg")
        info.external_attr = 0o120777 << 16
        zf.writestr(info, "/etc/passwd")
    for path, message in ((missing, "unvollständig"), (link, "Verweis")):
        with ZipFile(path) as zf, pytest.raises(ExchangeError, match=message):
            plan_placement(zf, read_manifest(zf), tmp_path / "t")


def test_renamed_numbers_the_longest_matching_stem() -> None:
    assert renamed("a/b.jpg.xmp", ["b"], 1) == "a/b-001.jpg.xmp"
    assert renamed("bild_x2.jpeg", ["bild_x2", "bild"], 2) == "bild_x2-002.jpeg"
    assert renamed("bild.jpeg.xmp", ["bild_x2", "bild"], 2) == "bild-002.jpeg.xmp"
    assert renamed("mdata/.json/B.json", ["b"], 3) == "mdata/.json/B-003.json"
    assert renamed("other.info.json", ["b"], 1) == "other-001.info.json"


def test_archive_names_and_pruning(tmp_path: Path) -> None:
    from datetime import datetime

    assert (
        archive_name("Privat KI", datetime(2026, 12, 18, 9, 5))
        == "yamm-Privat_KI-20261218-090500.zip"
    )
    old, new = _file(tmp_path / "old.zip", b""), _file(tmp_path / "new.zip", b"")
    os.utime(old, (1000, 1000))
    assert prune_old(tmp_path, 3600) == 1
    assert not old.exists() and new.exists()


def test_manifest_position_wins_for_new_images_and_fills_gaps() -> None:
    record = {"location": {"latitude": 48.137, "longitude": 11.575, "altitude": None}}
    new = CatalogImage(gps_latitude=1.0, gps_longitude=2.0, gps_source=GPS_EXIF)
    _location(new, record, new=True)
    assert (new.gps_latitude, new.gps_source) == (48.137, GPS_EXCHANGE)
    known = CatalogImage(gps_latitude=1.0, gps_longitude=2.0, gps_source=GPS_EXIF)
    _location(known, record, new=False)
    assert known.gps_latitude == 1.0  # only into a gap
    gap = CatalogImage(gps_latitude=None, gps_longitude=None, gps_source=None)
    _location(gap, record, new=False)
    assert gap.gps_latitude == 48.137
    removed = CatalogImage(gps_latitude=None, gps_longitude=None, gps_source=GPS_USER)
    _location(removed, record, new=True)
    assert removed.gps_latitude is None  # removed by hand stays removed
    _location(gap, {"location": {"latitude": "x"}}, new=True)  # unreadable: untouched
    assert gap.gps_latitude == 48.137
