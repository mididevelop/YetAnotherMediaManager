"""EXIF data of images: the lens name when the camera leaves ``LensModel`` empty."""

from pathlib import Path

import pytest
from PIL import Image
from PIL.TiffImagePlugin import IFDRational

from yamm.shared.exif import lens_name, read_exif


@pytest.mark.parametrize(
    ("model", "make", "specification", "name"),
    [
        ("E 55-210mm F4.5-6.3 OSS", None, [55, 210, 4.5, 6.3], "E 55-210mm F4.5-6.3 OSS"),
        (None, None, [105, 105, 1.4, 1.4], "105mm F1.4"),
        (None, None, (55, 210, 4.5, 6.3), "55-210mm F4.5-6.3"),
        (None, None, [24, 70, 2.8, 2.8], "24-70mm F2.8"),
        (None, "Samyang", [14, 14, 2.8, 2.8], "Samyang 14mm F2.8"),
        (None, None, [50, 50, 0, 0], "50mm"),  # f-numbers unknown
        (None, None, [0, 0, 0, 0], None),
        (None, None, None, None),
        (None, None, "nonsense", None),
    ],
)
def test_lens_name(
    model: str | None, make: str | None, specification: object, name: str | None
) -> None:
    assert lens_name(model, make, specification) == name


def test_read_exif_names_the_lens_of_a_jpeg_by_its_specification(tmp_path: Path) -> None:
    exif = Image.Exif()
    exif.get_ifd(0x8769)[0xA432] = tuple(
        IFDRational(n, d) for n, d in ((105, 1), (105, 1), (14, 10), (14, 10))
    )
    path = tmp_path / "a.jpg"
    Image.new("RGB", (8, 8)).save(path, exif=exif)
    assert read_exif(path).lens == "105mm F1.4"
