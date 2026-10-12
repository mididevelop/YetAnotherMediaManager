"""Export sets of AI generators: set folders, main images and their variants."""

from pathlib import Path

from yamm.shared.export_sets import drop_variants, export_set, superseded, variants_of


def _touch(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"")
    return path


def test_export_set_of_image_and_metadata_folders() -> None:
    s = Path("/ai/Tornado_Img(6)")
    for folder in (s / "img", s / "img/.jpeg", s / "mdata", s / "mdata/.json"):
        assert export_set(folder) == s
    assert export_set(Path("/ai/gen")) is None
    assert export_set(s / "img/sub") is None


def test_variants_are_dropped_in_favour_of_the_jpeg(tmp_path: Path) -> None:
    img = tmp_path / "set" / "img"
    jpeg = _touch(img / ".jpeg" / "a.jpeg")
    png = _touch(img / ".png" / "a.png")
    webp = _touch(img / ".webp" / "a.webp")
    only_png = _touch(img / ".png" / "b.png")
    only_webp = _touch(img / ".webp" / "c.webp")
    plain = _touch(tmp_path / "other" / ".png" / "a.png")  # no export set

    kept, variants = drop_variants([jpeg, png, webp, only_png, only_webp, plain])
    assert kept == [jpeg, only_png, only_webp, plain]
    assert variants == [png, webp]
    # the preferred file need not be part of the list
    assert drop_variants([png]) == ([], [png])

    found = variants_of([jpeg, only_png, plain])
    assert found == {jpeg: [png, webp]}


def test_superseded_variants_need_their_preferred_file() -> None:
    img = Path("/ai/set/img")
    jpeg, png, webp = img / ".jpeg/a.jpeg", img / ".png/a.png", img / ".webp/a.webp"
    only_png, only_webp = img / ".png/b.png", img / ".webp/b.webp"
    assert superseded([jpeg, png, webp, only_png, only_webp, Path("/x/.png/a.png")]) == [
        png,
        webp,
        only_webp,
    ]
    assert superseded([png]) == []
