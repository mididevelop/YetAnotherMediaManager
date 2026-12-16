"""Repairing truncated JPEG and PNG files: cropping, rewriting, metadata, refusals."""

from pathlib import Path

import pytest
from PIL import Image, ImageFile, PngImagePlugin

from yamm.shared.repair import (
    NotTruncatedError,
    RepairError,
    RepairMode,
    complete_height,
    repair_image,
)


def _truncate(path: Path) -> Path:
    data = path.read_bytes()
    path.write_bytes(data[: len(data) * 2 // 3])
    return path


def _noise(size: tuple[int, int] = (320, 240)) -> Image.Image:
    return Image.effect_noise(size, 64).convert("RGB")


def truncated_jpeg(path: Path, **options: object) -> Path:
    exif = Image.Exif()
    exif[0x010F] = "Kamera"
    _noise().save(path, "JPEG", quality=90, exif=exif.tobytes(), **options)
    return _truncate(path)


def truncated_png(path: Path) -> Path:
    info = PngImagePlugin.PngInfo()
    info.add_text("parameters", "a cat on a sofa")
    info.add_itxt("Beschreibung", "Ölbild")
    _noise().save(path, "PNG", pnginfo=info)
    return _truncate(path)


def _decoded(path: Path) -> Image.Image:
    with Image.open(path) as img:
        img.load()  # strictly: a repaired file is complete
        return img.copy()


def test_crop_removes_the_grey_strip_of_a_jpeg(tmp_path: Path) -> None:
    source = truncated_jpeg(tmp_path / "a.jpg")
    target = tmp_path / "a.repaired.jpg"
    repaired = repair_image(source, target, RepairMode.CROP)
    assert repaired.width == 320 and 0 < repaired.height < 240
    assert repaired.cropped == 240 - repaired.height
    assert repaired.height % 16 == 0  # whole block rows (4:2:0)
    img = _decoded(target)
    assert img.size == (320, repaired.height)
    assert img.getexif()[0x010F] == "Kamera"
    # no flat grey band is left at the bottom
    low, high = img.crop((0, img.height - 8, img.width, img.height)).convert("L").getextrema()
    assert high - low > 50


def test_rewrite_keeps_the_size_and_the_filled_part(tmp_path: Path) -> None:
    source = truncated_jpeg(tmp_path / "a.jpg")
    target = tmp_path / "a.repaired.jpg"
    repaired = repair_image(source, target, RepairMode.REWRITE)
    assert (repaired.width, repaired.height, repaired.cropped) == (320, 240, 0)
    img = _decoded(target)
    assert img.crop((0, 230, 320, 240)).convert("L").getextrema() == (128, 128)


def test_png_keeps_its_text_chunks(tmp_path: Path) -> None:
    source = truncated_png(tmp_path / "p.png")
    target = tmp_path / "p.repaired.png"
    repaired = repair_image(source, target, RepairMode.CROP)
    assert 0 < repaired.height < 240
    img = _decoded(target)
    assert img.info["parameters"] == "a cat on a sofa"
    assert img.info["Beschreibung"] == "Ölbild"


def test_progressive_jpeg_cannot_be_cropped(tmp_path: Path) -> None:
    source = truncated_jpeg(tmp_path / "p.jpg", progressive=True)
    target = tmp_path / "p.repaired.jpg"
    with pytest.raises(RepairError, match="nur neu schreiben"):
        repair_image(source, target, RepairMode.CROP)
    assert not target.exists()
    assert repair_image(source, target, RepairMode.REWRITE).height == 240


def test_intact_and_unreadable_files_are_refused(tmp_path: Path) -> None:
    intact = tmp_path / "ok.jpg"
    _noise().save(intact)
    with pytest.raises(NotTruncatedError):
        repair_image(intact, tmp_path / "ok2.jpg", RepairMode.CROP)
    broken = tmp_path / "broken.jpg"
    broken.write_bytes(b"no image")
    with pytest.raises(RepairError, match="nicht lesbar"):
        repair_image(broken, tmp_path / "broken2.jpg", RepairMode.REWRITE)
    assert not (tmp_path / "ok2.jpg").exists() and not (tmp_path / "broken2.jpg").exists()


def test_an_existing_target_is_not_overwritten(tmp_path: Path) -> None:
    source = truncated_jpeg(tmp_path / "a.jpg")
    target = tmp_path / "taken.jpg"
    target.write_bytes(b"keep")
    with pytest.raises(FileExistsError):
        repair_image(source, target, RepairMode.CROP)
    assert target.read_bytes() == b"keep"


def test_complete_height_of_a_strip_in_mid_row(tmp_path: Path) -> None:
    source = truncated_jpeg(tmp_path / "a.jpg", subsampling=0)  # 4:4:4: 8-pixel block rows
    ImageFile.LOAD_TRUNCATED_IMAGES = True
    try:
        with Image.open(source) as img:
            img.load()
            rows = complete_height(img)
            assert rows % 8 == 0 and rows < 240
            # the last kept row ends with real pixels, the next one with the fill
            assert img.getpixel((319, rows - 1)) != (128, 128, 128) or rows == 0
            assert img.getpixel((319, rows)) == (128, 128, 128)
    finally:
        ImageFile.LOAD_TRUNCATED_IMAGES = False
