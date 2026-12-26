"""The most important EXIF data of an image: capture date, camera, lens, exposure, position.

Also the image's orientation (EXIF ``Orientation``): cameras store a picture taken
upright as it left the sensor and only note how to turn it.
"""

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from PIL import Image, UnidentifiedImageError

from yamm.shared.files import is_pdf, is_raw, is_video
from yamm.shared.geo import GeoPoint, altitude_of, from_dms, point_or_none

_EXIF_IFD = 0x8769
_GPS_IFD = 0x8825
_GPS_LATITUDE_REF, _GPS_LATITUDE, _GPS_LONGITUDE_REF, _GPS_LONGITUDE = 1, 2, 3, 4
_GPS_ALTITUDE_REF, _GPS_ALTITUDE = 5, 6
_ORIENTATION = 0x0112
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
_LENS_MAKE, _LENS_SPECIFICATION = 0xA433, 0xA432

#: how to turn the pixels upright for each EXIF orientation (1: already upright)
_UPRIGHT = {
    2: Image.Transpose.FLIP_LEFT_RIGHT,
    3: Image.Transpose.ROTATE_180,
    4: Image.Transpose.FLIP_TOP_BOTTOM,
    5: Image.Transpose.TRANSPOSE,
    6: Image.Transpose.ROTATE_270,
    7: Image.Transpose.TRANSVERSE,
    8: Image.Transpose.ROTATE_90,
}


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
    gps_latitude: float | None = None
    gps_longitude: float | None = None
    gps_altitude: float | None = None

    @property
    def location(self) -> GeoPoint | None:
        """Where the image was taken (``None``: not in the file)."""
        return point_or_none(self.gps_latitude, self.gps_longitude, self.gps_altitude)


def location_fields(point: GeoPoint | None) -> dict[str, object]:
    """Return the ``gps_*`` fields of ``point`` (all ``None`` without one)."""
    if point is None:
        return {"gps_latitude": None, "gps_longitude": None, "gps_altitude": None}
    return {
        "gps_latitude": point.latitude,
        "gps_longitude": point.longitude,
        "gps_altitude": point.altitude,
    }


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


def _short(number: float) -> str:
    return f"{round(number, 1):g}"


def lens_name(
    model: str | None, make: str | None = None, specification: object = None
) -> str | None:
    """Name the lens: ``LensModel``, else after ``LensSpecification`` (``105mm F1.4``).

    Manual and adapted lenses often leave ``LensModel`` empty; the camera may still note
    focal length and aperture range (min/max focal length, smallest f-number at each).
    ``make`` (``LensMake``) goes in front if known. ``None`` if neither is there.
    """
    if model:
        return model
    if not isinstance(specification, list | tuple) or len(specification) < 2:  # noqa: PLR2004
        return None
    values = [_exif_number(v) for v in specification[:4]]
    wide, tele = values[0], values[1]
    if wide is None:
        return None
    name = f"{_short(wide)}mm" if tele in (None, wide) else f"{_short(wide)}-{_short(tele)}mm"
    apertures = [v for v in values[2:4] if v is not None]
    if apertures:
        low, high = apertures[0], apertures[-1]
        name += f" F{_short(low)}" if low == high else f" F{_short(low)}-{_short(high)}"
    return f"{make} {name}" if make else name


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
        "lens": lens_name(
            _exif_text(ifd.get(_LENS_MODEL)),
            _exif_text(ifd.get(_LENS_MAKE)),
            ifd.get(_LENS_SPECIFICATION),
        ),
        "exposure_time": round(exposure, 6) if exposure else None,
        "aperture": round(aperture, 2) if aperture else None,
        "iso": round(iso) if iso else None,
        "focal_length": round(focal, 1) if focal else None,
    }


def exif_gps(img: Image.Image) -> dict[str, object]:
    """Position from the EXIF GPS block (``gps_*`` keys; ``None`` values without one)."""
    try:
        gps = img.getexif().get_ifd(_GPS_IFD)
    except OSError, SyntaxError, ValueError, KeyError:  # a broken GPS block: no position
        gps = {}
    point = point_or_none(
        from_dms(gps.get(_GPS_LATITUDE), gps.get(_GPS_LATITUDE_REF)),
        from_dms(gps.get(_GPS_LONGITUDE), gps.get(_GPS_LONGITUDE_REF)),
        altitude_of(gps.get(_GPS_ALTITUDE), gps.get(_GPS_ALTITUDE_REF)),
    )
    return location_fields(point)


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
    if is_raw(path):
        from yamm.shared.raw import read_raw  # noqa: PLC0415 - raw imports this module

        try:
            info = read_raw(path)
        except OSError:
            return ExifInfo()
        return ExifInfo(taken_at=info.taken_at, **info.camera)  # type: ignore[arg-type]
    try:
        with Image.open(path) as img:
            taken = exif_date(img)
            camera = exif_camera(img) | exif_gps(img)
    except UnidentifiedImageError, OSError:
        return ExifInfo()
    return ExifInfo(taken_at=taken, **camera)  # type: ignore[arg-type]


def read_location(path: Path) -> GeoPoint | None:
    """Where the file says it was taken (blocking): EXIF, RAW or video metadata."""
    if is_pdf(path):
        return None
    if is_video(path):
        from yamm.shared.video import VideoError, probe, video_installed  # noqa: PLC0415

        if not video_installed():
            return None
        try:
            return probe(path).location
        except VideoError, OSError:
            return None
    return read_exif(path).location


def upright_method(img: Image.Image) -> Image.Transpose | None:
    """How to turn ``img`` upright by its EXIF orientation (``None``: it is upright)."""
    try:
        orientation = img.getexif().get(_ORIENTATION)
    except OSError, SyntaxError, ValueError:  # a broken EXIF block: show it as stored
        return None
    return _UPRIGHT.get(orientation) if isinstance(orientation, int) else None


def is_turned(path: Path) -> bool:
    """Whether the image file has to be turned to stand upright (header only, blocking).

    RAW previews are turned when they are read, so a RAW file never counts.
    """
    if is_video(path) or is_pdf(path) or is_raw(path):
        return False
    try:
        with Image.open(path) as img:
            return upright_method(img) is not None
    except UnidentifiedImageError, OSError:
        return False
