"""``yamm-image-check``: broken, truncated and crashing image files are found."""

import os
from pathlib import Path

import pytest
from PIL import Image

from yamm.apps.thumbnail_viewer.image_check import (
    CRASH,
    ImageReport,
    check_image,
    check_images,
    collect,
    main,
)


def _jpeg(path: Path, size: tuple[int, int] = (64, 48)) -> Path:
    Image.effect_noise(size, 60).convert("RGB").save(path, "JPEG")
    return path


def _crash_on_c(path: Path, max_megapixels: float) -> ImageReport:
    if path.name.startswith("c"):
        os._exit(9)  # like a decoder crash or the OOM killer
    return check_image(path, max_megapixels)


def test_findings(tmp_path: Path) -> None:
    good = _jpeg(tmp_path / "good.jpg")
    assert check_image(good).ok

    cut = tmp_path / "cut.jpg"
    cut.write_bytes(good.read_bytes()[:-400])
    assert check_image(cut).problem == "abgeschnitten (Datei endet zu früh)"

    (tmp_path / "empty.jpg").write_bytes(b"")
    assert check_image(tmp_path / "empty.jpg").problem == "leere Datei (0 Byte)"

    (tmp_path / "junk.png").write_bytes(b"no image at all")
    assert (check_image(tmp_path / "junk.png").problem or "").startswith(
        "nicht lesbar: UnidentifiedImageError"
    )

    frames = [Image.new("RGB", (10, 10), c) for c in ("red", "green", "blue")]
    frames[0].save(tmp_path / "anim.gif", save_all=True, append_images=frames[1:])
    report = check_image(tmp_path / "anim.gif")
    assert (report.ok, report.format, report.frames) == (True, "GIF", 3)

    renamed = tmp_path / "png.jpg"
    Image.new("RGB", (10, 10)).save(renamed, "PNG")
    assert check_image(renamed).warnings == ("Endung .jpg passt nicht zum Format PNG",)
    big = check_image(good, max_megapixels=0.001)
    assert big.problem is None and big.warnings[0].startswith("sehr groß: 64×48")


def test_a_crashing_file_is_found_and_the_rest_checked(tmp_path: Path) -> None:
    files = [_jpeg(tmp_path / f"{name}.jpg") for name in ("a", "b", "c", "d", "e")]
    summary = check_images(files, workers=2, check=_crash_on_c)
    assert summary.checked == 5
    assert [(r.path.name, r.problem) for r in summary.problems] == [("c.jpg", CRASH)]


def test_cli(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    sub = tmp_path / "sub"
    sub.mkdir()
    _jpeg(tmp_path / "good.jpg")
    (sub / "junk.jpg").write_bytes(b"junk")
    assert collect([tmp_path], recursive=False) == [tmp_path / "good.jpg"]
    with pytest.raises(SystemExit) as exit_:
        main([str(tmp_path), "--list", "-w", "1"])
    assert exit_.value.code == 1
    out, err = capsys.readouterr()
    assert out.splitlines() == [str(sub / "junk.jpg")]
    assert "2 Dateien" in err and "1 fehlerhaft" in err
