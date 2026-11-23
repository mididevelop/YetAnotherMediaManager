"""Which removed files are gone for good (``catalog_removed_files`` pruning)."""

from pathlib import Path

from yamm.shared.db_maintenance import gone_files


def test_gone_files(tmp_path: Path) -> None:
    present = tmp_path / "fotos" / "da.jpg"
    present.parent.mkdir()
    present.touch()
    deleted = tmp_path / "fotos" / "weg.jpg"
    moved = tmp_path / "alt" / "2021" / "bild.jpg"  # whole folder moved elsewhere
    unplugged = tmp_path / "platte" / "urlaub" / "bild.jpg"  # images still listed below
    watched = tmp_path / "beobachtet" / "neu" / "bild.jpg"  # a watched folder below
    neighbour = tmp_path / "foto" / "bild.jpg"  # "foto-x" is known, not "foto/…"
    paths = [str(p) for p in (present, deleted, moved, unplugged, watched, neighbour)]
    known = [
        str(present.parent),
        str(tmp_path / "platte" / "urlaub" / "tag1"),
        str(tmp_path / "beobachtet"),
        str(tmp_path / "foto-x"),
        str(tmp_path / "foto" / "z"),
    ]

    assert gone_files([*paths, "relativ.jpg"], known) == [str(deleted), str(moved)]


def test_unreachable_root_keeps_everything(tmp_path: Path) -> None:
    # a media root not mounted (yamm-db outside the container): nothing below it is gone
    root = tmp_path / "srv" / "bilder"
    paths = [str(root / "a" / "1.jpg"), str(root / "b" / "2.jpg")]
    assert gone_files(paths, [str(root / "a"), str(root / "b")]) == []
