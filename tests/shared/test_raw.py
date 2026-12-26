"""Camera RAW files: suffixes, preview, development fallback, EXIF data, shared readers."""

from datetime import datetime
from pathlib import Path

import pytest
from PIL import Image

from yamm.apps.thumbnail_viewer.image_check import check_image, collect
from yamm.shared.exif import is_turned, read_exif
from yamm.shared.files import (
    RAW_SUFFIXES,
    is_media,
    is_raw,
    is_upscalable,
    iter_media,
    needs_rendering,
)
from yamm.shared.media import file_info, open_picture
from yamm.shared.raw import RawError, pair_companions, raw_installed, raw_picture, read_raw
from yamm.shared.thumbnails import ensure_thumbnail

from ..raw import make_dng, require_raw

#: the colour of the embedded preview (blue) and of the developed mosaic (red-ish)
PREVIEW_BLUE = (40, 90, 200)


def _is_preview(picture: Image.Image) -> bool:
    red, green, blue = picture.convert("RGB").getpixel((2, 2))  # type: ignore[misc]
    return blue > red and abs(blue - PREVIEW_BLUE[2]) < 20


@pytest.mark.parametrize("name", ["a.CR3", "a.nef", "a.Arw", "a.DNG", "a.3fr", "a.iiq"])
def test_is_raw_ignores_case(name: str) -> None:
    assert is_raw(Path(name))
    assert needs_rendering(Path(name))
    assert not is_upscalable(Path(name))


def test_raw_suffixes_are_lower_case() -> None:
    assert all(s == s.lower() and s.startswith(".") for s in RAW_SUFFIXES)
    assert not is_raw(Path("a.jpg")) and not is_raw(Path("a.tif"))


def test_is_media_counts_raw_only_when_allowed(tmp_path: Path) -> None:
    assert not is_media(Path("a.NEF"))
    assert is_media(Path("a.NEF"), raw=True)
    assert is_media(Path("a.jpg"), raw=True) and is_media(Path("a.jpg"))
    (tmp_path / "a.NEF").write_bytes(b"x")
    (tmp_path / "a.jpg").write_bytes(b"x")
    assert [p.name for p in iter_media(tmp_path)] == ["a.jpg"]
    assert [p.name for p in iter_media(tmp_path, raw=True)] == ["a.NEF", "a.jpg"]


def test_raw_installed_matches_imports() -> None:
    try:
        import exifread  # noqa: F401, PLC0415
        import rawpy  # noqa: F401, PLC0415
    except ImportError:
        assert not raw_installed()
    else:
        assert raw_installed()


def test_read_raw(tmp_path: Path) -> None:
    require_raw()
    info = read_raw(make_dng(tmp_path / "a.dng", size=(64, 48)))
    assert (info.width, info.height) == (64, 48)
    assert info.taken_at == datetime(2026, 5, 4, 12, 30, 15)
    assert info.camera == {
        "camera_maker": "YAMM",
        "camera_model": "Testcam",
        "lens": "YAMM 50mm F2.8",
        "exposure_time": 0.004,
        "aperture": 2.8,
        "iso": 400,
        "focal_length": 50.0,
        "gps_latitude": None,
        "gps_longitude": None,
        "gps_altitude": None,
    }


def test_read_raw_turns_the_size(tmp_path: Path) -> None:
    require_raw()
    info = read_raw(make_dng(tmp_path / "a.dng", size=(64, 48), orientation=6))
    assert (info.width, info.height) == (48, 64)


def test_raw_picture_uses_the_embedded_preview(tmp_path: Path) -> None:
    require_raw()
    path = make_dng(tmp_path / "a.dng", size=(64, 48), preview=(64, 48))
    with raw_picture(path) as picture:
        assert picture.size == (64, 48) and _is_preview(picture)
        assert "exif" not in picture.info


def test_raw_picture_turns_the_preview_upright(tmp_path: Path) -> None:
    require_raw()
    path = make_dng(tmp_path / "a.dng", preview=(64, 48), orientation=6)
    with raw_picture(path) as picture:
        assert picture.size == (48, 64)


def test_raw_picture_develops_without_preview(tmp_path: Path) -> None:
    require_raw()
    with raw_picture(make_dng(tmp_path / "a.dng", size=(64, 48), preview=None)) as picture:
        assert picture.size == (32, 24)  # half size
        assert not _is_preview(picture)


def test_raw_picture_develops_if_the_preview_is_too_small(tmp_path: Path) -> None:
    require_raw()
    path = make_dng(tmp_path / "a.dng", size=(64, 48), preview=(32, 24))
    with raw_picture(path) as picture:
        assert _is_preview(picture)
    with raw_picture(path, min_size=64) as picture:
        assert not _is_preview(picture)


def test_raw_picture_develops_if_the_preview_is_a_crop(tmp_path: Path) -> None:
    require_raw()
    # like Sony's 16:9 preview of a 3:2 picture: it would cut off the top and bottom
    path = make_dng(tmp_path / "a.dng", size=(64, 48), preview=(64, 36))
    with raw_picture(path) as picture:
        assert picture.size == (32, 24) and not _is_preview(picture)


def test_raw_picture_decodes_a_big_preview_at_a_reduced_scale(tmp_path: Path) -> None:
    require_raw()
    path = make_dng(tmp_path / "a.dng", size=(64, 48), preview=(1024, 768))
    with raw_picture(path, 256) as picture:
        assert picture.size == (256, 192) and _is_preview(picture)  # JPEG scale 1/4
    with raw_picture(path, 300) as picture:
        assert picture.size == (512, 384)  # 1/4 would be smaller than asked
    with raw_picture(path) as picture:
        assert picture.size == (1024, 768)  # whole without a size


def test_raw_picture_turns_a_reduced_preview(tmp_path: Path) -> None:
    require_raw()
    path = make_dng(tmp_path / "a.dng", preview=(1024, 768), orientation=6)
    with raw_picture(path, 256) as picture:
        assert picture.size == (192, 256)


def test_read_raw_names_the_lens_by_its_specification(tmp_path: Path) -> None:
    require_raw()
    info = read_raw(make_dng(tmp_path / "a.dng", lens=None))
    assert info.camera["lens"] == "105mm F1.4"
    assert read_exif(tmp_path / "a.dng").lens == "105mm F1.4"


def test_raw_errors_are_os_errors(tmp_path: Path) -> None:
    require_raw()
    broken = tmp_path / "broken.nef"
    broken.write_bytes(b"not a raw file at all")
    with pytest.raises(RawError):
        read_raw(broken)
    with pytest.raises(OSError):
        raw_picture(broken)


def test_without_the_extra_raw_files_raise(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("yamm.shared.raw.raw_installed", lambda: False)
    with pytest.raises(RawError, match="uv sync --extra raw"):
        read_raw(tmp_path / "a.dng")
    assert read_exif(tmp_path / "a.dng").camera_model is None


def test_shared_readers_know_raw(tmp_path: Path) -> None:
    require_raw()
    path = make_dng(tmp_path / "a.dng", size=(64, 48), preview=(64, 48), orientation=6)
    with open_picture(path) as picture:
        assert picture.size == (48, 64)
    info = file_info(path)
    assert (info.width, info.height) == (48, 64)
    exif = read_exif(path)
    assert exif.camera_model == "Testcam" and exif.iso == 400
    assert exif.taken_at == datetime(2026, 5, 4, 12, 30, 15)
    assert not is_turned(path)  # the preview is turned when it is read


def test_thumbnail_and_display_copy_of_a_raw_file(tmp_path: Path) -> None:
    require_raw()
    path = make_dng(tmp_path / "a.dng", size=(64, 48), preview=(64, 48), orientation=6)
    thumb = ensure_thumbnail(path, tmp_path / "thumb.webp", (16, 16))
    assert thumb.created and not thumb.truncated
    with Image.open(thumb.path) as img:
        assert img.size == (12, 16) and _is_preview(img)


def test_image_check_reads_raw_files(tmp_path: Path) -> None:
    require_raw()
    good = make_dng(tmp_path / "good.dng")
    broken = tmp_path / "broken.cr2"
    broken.write_bytes(b"nope")
    report = check_image(good)
    assert report.ok and report.format == "RAW" and (report.width, report.height) == (64, 48)
    assert check_image(broken).problem is not None
    assert collect([tmp_path], recursive=True) == [broken, good]


def test_pair_companions_pairs_raw_and_jpeg_ignoring_case() -> None:
    files = [Path("/a/IMG_0042.CR3"), Path("/a/img_0042.JPG"), Path("/a/other.jpg")]
    pairing = pair_companions(files)
    assert pairing.pairs == {Path("/a/IMG_0042.CR3"): Path("/a/img_0042.JPG")}
    assert pairing.companions == {Path("/a/img_0042.JPG")} and pairing.ambiguous == []


def test_pair_companions_leaves_ambiguous_names_single() -> None:
    files = [Path("/a/x.nef"), Path("/a/x.dng"), Path("/a/x.jpg"), Path("/a/y.arw")]
    files += [Path("/a/y.jpg"), Path("/a/y.jpeg")]
    pairing = pair_companions(files)
    assert pairing.pairs == {} and pairing.ambiguous == ["/a/x", "/a/y"]


def test_pair_companions_needs_the_same_folder() -> None:
    pairing = pair_companions([Path("/a/x.nef"), Path("/b/x.jpg"), Path("/c/z.jpg")])
    assert pairing.pairs == {} and pairing.ambiguous == []
