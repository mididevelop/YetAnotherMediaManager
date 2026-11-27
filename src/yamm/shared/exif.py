"""The most important EXIF data of an image: capture date, camera, lens and exposure."""

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from PIL import Image, UnidentifiedImageError

from yamm.shared.files import is_pdf, is_video

_EXIF_IFD = 0x8769
_DATE_TIME_ORIGINAL = 36867
_DATE_TIME = 306
_MAKE, _MODEL = 0x010F, 0x0110
_EXPOSURE_TIME, _F_NUMBER, _ISO, _FOCAL_LENGTH, _LENS_MODEL = (
    0x829A,
    0x829D,
    0x8827,
    0x920A,
    0xA434,
)


@dataclass(frozen=True, slots=True)
class ExifInfo:
    """Capture date, camera and exposure of one image (``None``: not in the file)."""

    taken_at: datetime | None = None
    camera_maker: str | None = None
    camera_model: str | None = None
    lens: str | None = None
    exposure_time: float | None = None
    aperture: float | None = None
    iso: int | None = None
    focal_length: float | None = None


def _exif_text(value: object) -> str | None:
    text = value.strip().strip("\x00").strip() if isinstance(value, str) else ""
    return text or None


def _exif_number(value: object) -> float | None:
    if isinstance(value, tuple):  # some files store a list of values
        value = value[0] if value else None
    try:
        number = float(value)  # type: ignore[arg-type]  # IFDRational, int, float
    except TypeError, ValueError, ZeroDivisionError:
        return None
    return number if number > 0 else None


def exif_camera(img: Image.Image) -> dict[str, object]:
    """Camera, lens and exposure from the EXIF data (``CAMERA_FIELDS`` keys)."""
    exif = img.getexif()
    ifd = exif.get_ifd(_EXIF_IFD)
    iso = _exif_number(ifd.get(_ISO))
    exposure = _exif_number(ifd.get(_EXPOSURE_TIME))
    aperture = _exif_number(ifd.get(_F_NUMBER))
    focal = _exif_number(ifd.get(_FOCAL_LENGTH))
    return {
        "camera_maker": _exif_text(exif.get(_MAKE)),
        "camera_model": _exif_text(exif.get(_MODEL)),
        "lens": _exif_text(ifd.get(_LENS_MODEL)),
        "exposure_time": round(exposure, 6) if exposure else None,
        "aperture": round(aperture, 2) if aperture else None,
        "iso": round(iso) if iso else None,
        "focal_length": round(focal, 1) if focal else None,
    }


def exif_date(img: Image.Image) -> datetime | None:
    """Capture date (``DateTimeOriginal``, else ``DateTime``) or ``None``."""
    exif = img.getexif()
    raw = exif.get_ifd(_EXIF_IFD).get(_DATE_TIME_ORIGINAL) or exif.get(_DATE_TIME)
    if not isinstance(raw, str):
        return None
    try:
        return datetime.strptime(raw.strip().rstrip("\x00")[:19], "%Y:%m:%d %H:%M:%S")
    except ValueError:
        return None


def read_exif(path: Path) -> ExifInfo:
    """Read the EXIF data of an image file (blocking); empty for videos, PDFs and errors."""
    if is_video(path) or is_pdf(path):
        return ExifInfo()
    try:
        with Image.open(path) as img:
            taken = exif_date(img)
            camera = exif_camera(img)
    except UnidentifiedImageError, OSError:
        return ExifInfo()
    return ExifInfo(taken_at=taken, **camera)  # type: ignore[arg-type]
