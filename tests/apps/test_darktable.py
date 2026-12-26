"""Darktable reader tests against a synthetic library (Darktable 5.x schema subset)."""

import hashlib
import sqlite3
from datetime import datetime
from pathlib import Path

import pytest

from yamm.apps.darktable_manager.library import (
    DarktableError,
    DarktableFiles,
    DarktableLibrary,
    decode_rating,
    decode_timestamp,
    snapshot,
)
from yamm.apps.darktable_manager.models import CameraData, ColorLabel, DtTag, TextMetadata
from yamm.apps.darktable_manager.paths import to_local, windows_to_local
from yamm.apps.darktable_manager.settings import DarktableSettings
from yamm.apps.darktable_manager.tags import ancestors, complete_hierarchy
from yamm.shared.geo import GeoPoint

# 2025-12-04 12:00:00 as GTimeSpan (µs since 0001-01-01)
TAKEN = int((datetime(2025, 12, 4, 12) - datetime(1, 1, 1)).total_seconds() * 1_000_000)


@pytest.fixture
def darktable(tmp_path: Path) -> DarktableFiles:
    files = DarktableFiles(tmp_path / "library.db", tmp_path / "data.db")
    with sqlite3.connect(files.library) as db:
        db.executescript(
            f"""
            CREATE TABLE db_info (key VARCHAR PRIMARY KEY, value VARCHAR);
            INSERT INTO db_info VALUES ('version', '57');
            CREATE TABLE film_rolls (id INTEGER PRIMARY KEY, access_timestamp INTEGER,
                                     folder VARCHAR(1024) NOT NULL);
            CREATE TABLE images (id INTEGER PRIMARY KEY, film_id INTEGER, filename VARCHAR,
                                 version INTEGER, width INTEGER, height INTEGER,
                                 datetime_taken INTEGER, import_timestamp INTEGER DEFAULT -1,
                                 change_timestamp INTEGER DEFAULT -1, flags INTEGER,
                                 maker_id INTEGER, model_id INTEGER, lens_id INTEGER,
                                 exposure REAL, aperture REAL, iso REAL, focal_length REAL,
                                 group_id INTEGER, latitude REAL, longitude REAL,
                                 altitude REAL);
            CREATE TABLE makers (id INTEGER PRIMARY KEY, name VARCHAR);
            CREATE TABLE models (id INTEGER PRIMARY KEY, name VARCHAR);
            CREATE TABLE lens (id INTEGER PRIMARY KEY, name VARCHAR);
            CREATE TABLE meta_data (id INTEGER, key INTEGER, value VARCHAR);
            INSERT INTO makers VALUES (1, 'SONY'), (2, '');
            INSERT INTO models VALUES (1, 'ILCE-5000');
            INSERT INTO lens VALUES (1, 'E 55-210mm F4.5-6.3 OSS');
            INSERT INTO meta_data VALUES (10, 2, 'Sunset'), (10, 0, 'Midi'), (10, 5, ' ');
            CREATE TABLE tagged_images (imgid INTEGER, tagid INTEGER, position INTEGER,
                                        PRIMARY KEY (imgid, tagid));
            CREATE TABLE color_labels (imgid INTEGER, color INTEGER);
            INSERT INTO film_rolls VALUES (1, 0, 'D:\\pics\\2025'), (2, 0, '/home/u/pics');
            INSERT INTO images VALUES
                (10, 1, 'a.jpg', 0, 800, 600, {TAKEN}, {TAKEN}, -1, 3,
                 1, 1, 1, 0.004, 6.3, 100, 145, 10, 48.1371, 11.5754, 520.0),
                (11, 1, 'b.jpg', 0, 0, 0, 0, -1, -1, 6, 2, 0, 0, 0, 0, 0, 0, 10,
                 NULL, NULL, NULL),
                (12, 2, 'c.png', 1, 10, 20, -1, -1, -1, 8 | 5,
                 NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL);
            INSERT INTO tagged_images VALUES (10, 1, 0), (10, 2, 0), (11, 2, 0), (12, 99, 0);
            INSERT INTO color_labels VALUES (10, 3), (10, 0);
            """
        )
    with sqlite3.connect(files.data) as db:
        db.executescript(
            """
            CREATE TABLE tags (id INTEGER PRIMARY KEY, name VARCHAR, synonyms VARCHAR,
                               flags INTEGER);
            INSERT INTO tags VALUES (1, 'beach', 'strand, sea', 0), (2, 'colors|red', NULL, 0),
                                    (99, 'darktable|format|png', NULL, 0);
            """
        )
    return files


def _digest(files: DarktableFiles) -> list[tuple[str, int]]:
    return [
        (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns)
        for p in (files.library, files.data)
    ]


def test_reads_images_tags_and_never_touches_originals(
    darktable: DarktableFiles, tmp_path: Path
) -> None:
    before = _digest(darktable)
    copies = snapshot(darktable, tmp_path / "snap")
    with DarktableLibrary(copies) as lib:
        assert lib.schema_version() == 57
        assert [r.local_folder for r in lib.film_rolls()] == [
            Path("/mnt/d/pics/2025"),
            Path("/home/u/pics"),
        ]
        a, b, c = lib.iter_images()
        tags = lib.tags()
        usage = lib.tag_usage()
        links = list(lib.iter_image_tags())

    assert a.source_path == "D:\\pics\\2025\\a.jpg"
    assert a.local_path == Path("/mnt/d/pics/2025/a.jpg")
    assert (a.width, a.height, a.rating, a.rejected) == (800, 600, 3, False)
    assert a.taken_at == datetime(2025, 12, 4, 12)
    assert a.color_labels == (ColorLabel.RED, ColorLabel.BLUE)
    assert a.camera == CameraData(
        maker="SONY",
        model="ILCE-5000",
        lens="E 55-210mm F4.5-6.3 OSS",
        exposure_time=pytest.approx(0.004),
        aperture=pytest.approx(6.3),
        iso=100,
        focal_length=145,
    )
    assert a.texts == TextMetadata(title="Sunset", creator="Midi")  # blank notes: none
    assert b.camera == CameraData() and c.camera == CameraData()
    assert a.location == GeoPoint(48.1371, 11.5754, 520.0)
    assert b.location is None and c.location is None  # NULL: no geotag
    assert (b.width, b.taken_at, b.rating, b.rejected) == (None, None, 0, True)
    # b is grouped with its leader a; a leader or an ungrouped image has no group id
    assert (a.group_id, b.group_id, c.group_id) == (None, 10, None)
    assert (c.local_path, c.version, c.rating, c.rejected) == (
        Path("/home/u/pics/c.png"),
        1,
        5,
        True,
    )

    assert [t.path for t in tags] == ["beach", "colors|red"]  # internal tag filtered
    assert tags[0].synonyms == ("strand", "sea")
    assert usage == {1: 1, 2: 2, 99: 1}
    assert (10, 2) in {(link.image_id, link.tag_id) for link in links}
    assert _digest(darktable) == before
    assert sorted(p.name for p in darktable.library.parent.iterdir()) == [
        "data.db",
        "library.db",
        "snap",
    ]


def test_pairing_accepts_matching_databases(darktable: DarktableFiles) -> None:
    with DarktableLibrary(darktable) as lib:
        assert lib.tag_link_pairing() == (4, 0)
        lib.check_pairing()


def test_pairing_rejects_foreign_data_db(darktable: DarktableFiles, tmp_path: Path) -> None:
    foreign = tmp_path / "other" / "data.db"
    foreign.parent.mkdir()
    with sqlite3.connect(foreign) as db:  # a fresh installation: only internal tags
        db.executescript(
            "CREATE TABLE tags (id INTEGER PRIMARY KEY, name VARCHAR, synonyms VARCHAR,"
            " flags INTEGER); INSERT INTO tags VALUES (1, 'darktable|format|jpg', NULL, 0);"
        )
    with DarktableLibrary(DarktableFiles(darktable.library, foreign)) as lib:
        assert lib.tag_link_pairing() == (4, 3)
        with pytest.raises(DarktableError, match="do not belong together"):
            lib.check_pairing()


def test_pairing_tolerates_few_stale_links(darktable: DarktableFiles) -> None:
    with sqlite3.connect(darktable.library) as db:
        db.executemany(
            "INSERT INTO tagged_images VALUES (?, 1, 0)", [(1000 + n,) for n in range(40)]
        )
        db.execute("INSERT INTO tagged_images VALUES (10, 12345, 0)")
    with DarktableLibrary(darktable, immutable=False) as lib:
        assert lib.tag_link_pairing() == (45, 1)
        lib.check_pairing()


def test_library_rejects_writes(darktable: DarktableFiles) -> None:
    with DarktableLibrary(darktable) as lib, pytest.raises(sqlite3.OperationalError):
        lib._conn.execute("DELETE FROM images")


def test_missing_database_raises(tmp_path: Path) -> None:
    from yamm.apps.darktable_manager.library import DarktableError

    with pytest.raises(DarktableError):
        snapshot(DarktableFiles(tmp_path / "x.db", tmp_path / "y.db"), tmp_path / "s")


@pytest.mark.parametrize(
    ("flags", "expected"),
    [(0, (0, False)), (1, (1, False)), (5, (5, False)), (6, (0, True)), (8 | 2, (2, True))],
)
def test_decode_rating(flags: int, expected: tuple[int, bool]) -> None:
    assert decode_rating(flags) == expected


def test_decode_timestamp() -> None:
    assert decode_timestamp(TAKEN) == datetime(2025, 12, 4, 12)
    assert decode_timestamp(-1) is None and decode_timestamp(None) is None
    assert decode_timestamp(1_700_000_000) == datetime.fromtimestamp(1_700_000_000)


@pytest.mark.parametrize(
    ("raw", "local"),
    [
        ("D:\\bilder", "/mnt/d/bilder"),
        ("c:/Users/x", "/mnt/c/Users/x"),
        ("/home/u/pics", "/home/u/pics"),
    ],
)
def test_windows_to_local(raw: str, local: str) -> None:
    assert windows_to_local(raw) == Path(local)


@pytest.mark.parametrize(
    ("raw", "local"),
    [
        ("D:\\bilder\\to_upscale\\a.jpg", "/daten/a.jpg"),
        ("d:/Bilder/to_upscale/x/b.png", "/daten/x/b.png"),
        ("D:\\bilder\\to_upscale", "/daten"),
        ("D:\\bilder\\to_upscale_old\\a.jpg", "/mnt/d/bilder/to_upscale_old/a.jpg"),
        ("D:\\bilder\\to_upscale\\keep\\c.jpg", "/archiv/c.jpg"),
        ("/home/u/pics/c.png", "/bilder/c.png"),
        ("/home/U/pics/c.png", "/home/U/pics/c.png"),
    ],
)
def test_to_local_path_map(raw: str, local: str) -> None:
    path_map = (
        ("D:\\bilder\\to_upscale\\", Path("/daten")),
        ("D:\\bilder\\to_upscale\\keep", Path("/archiv")),
        ("/home/u/pics", Path("/bilder")),
    )
    assert to_local(raw, path_map) == Path(local)


def test_library_applies_path_map(darktable: DarktableFiles) -> None:
    path_map = (("d:\\PICS", Path("/daten")),)
    with DarktableLibrary(darktable, path_map=path_map) as lib:
        assert [r.local_folder for r in lib.film_rolls()] == [
            Path("/daten/2025"),
            Path("/home/u/pics"),
        ]
        assert [i.local_path for i in lib.iter_images()][0] == Path("/daten/2025/a.jpg")


def test_settings_path_map_json_and_apache() -> None:
    from yamm.shared.config import parse_apache

    json_style = {"Darktable": {"PathMap": {"D:\\bilder\\to_upscale": "/daten"}}}
    apache = parse_apache(
        '<Darktable>\n  <PathMap>\n    "D:\\bilder\\to_upscale"  /daten\n'
        "  </PathMap>\n</Darktable>\n"
    )
    for config in (json_style, apache):
        settings = DarktableSettings.from_config(config)
        assert settings.path_map == (("D:\\bilder\\to_upscale", Path("/daten")),)
    assert DarktableSettings.from_config({}).path_map == ()


def test_complete_hierarchy_adds_missing_parents() -> None:
    tags = complete_hierarchy([DtTag(1, "bikini|black"), DtTag(2, "Beach"), DtTag(3, "a|b|c")])
    assert [(t.path, t.id, t.depth) for t in tags] == [
        ("a", None, 0),
        ("a|b", None, 1),
        ("a|b|c", 3, 2),
        ("Beach", 2, 0),
        ("bikini", None, 0),
        ("bikini|black", 1, 1),
    ]
    assert tags[2].name == "c" and tags[2].parent_path == "a|b"
    assert ancestors("a|b|c") == ["a", "a|b"]


def test_settings_default_data_next_to_library() -> None:
    settings = DarktableSettings.from_config({"Darktable": {"Library": "/x/library.db"}})
    assert settings.data == Path("/x/data.db")


def test_snapshot_keeps_source_file_names(darktable: DarktableFiles, tmp_path: Path) -> None:
    private = darktable.library.with_name("library-privat.db")
    darktable.library.rename(private)
    copies = snapshot(DarktableFiles(private, darktable.data), tmp_path / "snap")
    assert (copies.library.name, copies.data.name) == ("library-privat.db", "data.db")
    with DarktableLibrary(copies) as lib:
        assert len(list(lib.iter_images())) == 3


def test_snapshot_rejects_identical_names(darktable: DarktableFiles, tmp_path: Path) -> None:
    from yamm.apps.darktable_manager.library import DarktableError

    other = tmp_path / "other"
    other.mkdir()
    data = other / "library.db"
    data.write_bytes(darktable.data.read_bytes())
    with pytest.raises(DarktableError):
        snapshot(DarktableFiles(darktable.library, data), tmp_path / "snap")
