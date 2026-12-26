"""Where an image was taken: coordinates from EXIF, XMP, videos and typed input.

Pure functions without database or network (``specs/gps.md``): degrees, minutes and
seconds to decimal degrees, the XMP form ``48,8.2200N``, ISO 6709 strings of videos
(``+48.1371+011.5754+520.000/``) and the coordinates people paste (decimal, with
degree signs, or a map link).
"""

import math
import re
from dataclasses import dataclass
from typing import Final

#: mean earth radius in km (great-circle distances)
EARTH_RADIUS_KM: Final = 6371.0088

_MAX_LATITUDE: Final = 90.0
_MAX_LONGITUDE: Final = 180.0
_MINUTES: Final = 60.0


class GeoError(ValueError):
    """Text or values that are no position."""


@dataclass(frozen=True, slots=True)
class GeoPoint:
    """A position on the earth (WGS84): degrees, south and west negative; metres."""

    latitude: float
    longitude: float
    #: metres above sea level (``None``: unknown)
    altitude: float | None = None

    def __post_init__(self) -> None:
        """Refuse latitudes and longitudes out of range (and NaN)."""
        if not (math.isfinite(self.latitude) and abs(self.latitude) <= _MAX_LATITUDE):
            raise GeoError(f"latitude out of range: {self.latitude}")
        if not (math.isfinite(self.longitude) and abs(self.longitude) <= _MAX_LONGITUDE):
            raise GeoError(f"longitude out of range: {self.longitude}")
        if self.altitude is not None and not math.isfinite(self.altitude):
            raise GeoError(f"altitude is no number: {self.altitude}")

    def rounded(self) -> GeoPoint:
        """Return the point to about 1 cm (7 decimals) and its altitude to 0.1 m."""
        return GeoPoint(
            round(self.latitude, 7),
            round(self.longitude, 7),
            round(self.altitude, 1) if self.altitude is not None else None,
        )


def point_or_none(
    latitude: float | None, longitude: float | None, altitude: float | None = None
) -> GeoPoint | None:
    """Return a point of the values, ``None`` if one is missing or out of range.

    Cameras without a fix often write 0/0: that counts as no position as well.
    """
    if latitude is None or longitude is None:
        return None
    if latitude == 0 and longitude == 0:
        return None
    try:
        altitude = altitude if altitude is not None and math.isfinite(altitude) else None
        return GeoPoint(float(latitude), float(longitude), altitude).rounded()
    except GeoError, TypeError, ValueError:
        return None


def _number(value: object) -> float | None:
    """Return the number of an EXIF value (int, float, IFDRational; ``0/0`` gives ``None``)."""
    try:
        number = float(value)  # type: ignore[arg-type]  # IFDRational, int, float, str
    except TypeError, ValueError, ZeroDivisionError:
        return None
    return number if math.isfinite(number) else None


def from_dms(values: object, ref: object = None) -> float | None:
    """Decimal degrees of EXIF degrees, minutes and seconds (``ref`` ``S`` or ``W``: negative).

    ``values`` is a sequence of up to three numbers (some writers store the minutes with
    decimals and no seconds) or a single number. ``None`` if it cannot be read.
    """
    if isinstance(values, list | tuple):
        parts = [_number(v) for v in values[:3]]
    else:
        parts = [_number(values)]
    if not parts or any(p is None for p in parts):
        return None
    degrees = 0.0
    for part, scale in zip(parts, (1.0, _MINUTES, _MINUTES * _MINUTES), strict=False):
        degrees += part / scale  # type: ignore[operator]  # checked above
    text = ref.decode("ascii", "ignore") if isinstance(ref, bytes) else ref
    if isinstance(text, str) and text.strip("\x00 ").upper()[:1] in {"S", "W"}:
        degrees = -degrees
    return degrees


def altitude_of(value: object, ref: object = None) -> float | None:
    """Metres of an EXIF ``GPSAltitude`` (``ref`` 1: below sea level)."""
    metres = _number(value)
    if metres is None:
        return None
    below = ref in (1, b"\x01", "1") or (isinstance(ref, bytes) and ref[:1] == b"\x01")
    return -metres if below else metres


# --- XMP ---------------------------------------------------------------------------------


def xmp_coordinate(value: float, *, latitude: bool) -> str:
    """Write a coordinate as XMP ``GPSCoordinate``: ``48,8.22000000N`` (degrees, minutes)."""
    positive, negative = ("N", "S") if latitude else ("E", "W")
    whole = abs(value)
    degrees = int(whole)
    minutes = (whole - degrees) * _MINUTES
    return f"{degrees},{minutes:.8f}{negative if value < 0 else positive}"


_XMP_COORDINATE = re.compile(
    r"^\s*(\d+(?:\.\d+)?)\s*,\s*(\d+(?:\.\d+)?)(?:\s*,\s*(\d+(?:\.\d+)?))?\s*([NSEW])\s*$",
    re.IGNORECASE,
)


def from_xmp_coordinate(text: str) -> float | None:
    """Read an XMP ``GPSCoordinate`` (``DDD,MM.mmk`` or ``DDD,MM,SSk``); ``None`` if not one."""
    match = _XMP_COORDINATE.match(text)
    if match is None:
        return None
    degrees, minutes, seconds, ref = match.groups()
    value = float(degrees) + float(minutes) / _MINUTES
    if seconds:
        value += float(seconds) / (_MINUTES * _MINUTES)
    return -value if ref.upper() in {"S", "W"} else value


def xmp_altitude(metres: float) -> tuple[str, str]:
    """``GPSAltitude`` (a rational in cm) and ``GPSAltitudeRef`` (0 above, 1 below sea level)."""
    return f"{round(abs(metres) * 100)}/100", "1" if metres < 0 else "0"


def from_xmp_altitude(value: str, ref: str | None) -> float | None:
    """Metres of an XMP ``GPSAltitude`` (``1234/10`` or ``123.4``)."""
    numerator, _, denominator = value.strip().partition("/")
    try:
        metres = float(numerator) / float(denominator or 1)
    except ValueError, ZeroDivisionError:
        return None
    if not math.isfinite(metres):
        return None
    return -metres if (ref or "").strip() == "1" else metres


# --- ISO 6709 (videos) -------------------------------------------------------------------

_ISO6709 = re.compile(r"^\s*([+-]\d+(?:\.\d+)?)([+-]\d+(?:\.\d+)?)([+-]\d+(?:\.\d+)?)?")


def from_iso6709(text: str | None) -> GeoPoint | None:
    """Read the decimal ISO 6709 form phones write into videos (``+48.1371+011.5754/``).

    Only the decimal degree form is read (the one MP4 and QuickTime files use).
    """
    if not text:
        return None
    match = _ISO6709.match(text)
    if match is None:
        return None
    lat, lon, alt = match.groups()
    return point_or_none(float(lat), float(lon), float(alt) if alt else None)


# --- typed input -------------------------------------------------------------------------

_LINK_PATTERNS: Final = (
    re.compile(r"@(-?\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?)"),  # Google Maps …/@48.1,11.5,15z
    re.compile(r"[?&](?:q|ll|query|mlat)=(-?\d+(?:\.\d+)?)(?:,|%2C|&mlon=)(-?\d+(?:\.\d+)?)"),
    re.compile(r"#map=\d+/(-?\d+(?:\.\d+)?)/(-?\d+(?:\.\d+)?)"),  # openstreetmap.org
    re.compile(r"geo:(-?\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?)"),
)
_DMS = re.compile(
    r"(\d+(?:[.,]\d+)?)\s*°\s*(?:(\d+(?:[.,]\d+)?)\s*['′’]\s*)?"
    r"(?:(\d+(?:[.,]\d+)?)\s*(?:\"|″|''|”)\s*)?([NSEWO])",
    re.IGNORECASE,
)
_DECIMAL_PAIR = re.compile(
    r"^\s*(-?\d+(?:\.\d+)?)\s*[,;\s]\s*(-?\d+(?:\.\d+)?)\s*$"  # 48.137, 11.575
)
_COMMA_DECIMAL_PAIR = re.compile(
    r"^\s*(-?\d+(?:,\d+)?)\s*[;\s]\s*(-?\d+(?:,\d+)?)\s*$"  # 48,137 11,575 (German)
)


def _point(latitude: float, longitude: float) -> GeoPoint:
    try:
        return GeoPoint(latitude, longitude).rounded()
    except GeoError as exc:
        raise GeoError(f"keine gültige Position: {exc}") from None


def _dms_value(match: re.Match[str]) -> tuple[float, str]:
    degrees, minutes, seconds, ref = match.groups()
    value = float(degrees.replace(",", "."))
    value += float((minutes or "0").replace(",", ".")) / _MINUTES
    value += float((seconds or "0").replace(",", ".")) / (_MINUTES * _MINUTES)
    ref = ref.upper().replace("O", "E")  # German "Ost"
    return (-value if ref in {"S", "W"} else value), ref


def parse_point(text: str) -> GeoPoint:
    """Read a position people paste: decimal degrees, degrees with ``°'"`` or a map link.

    ``48.137, 11.575`` · ``48,137 11,575`` · ``48°8'13.2"N 11°34'30"E`` ·
    ``https://www.google.com/maps/@48.137,11.575,15z`` · ``geo:48.137,11.575``.
    Raises :class:`GeoError` (German message) for anything else.
    """
    for pattern in _LINK_PATTERNS:
        if match := pattern.search(text):
            return _point(float(match[1]), float(match[2]))
    dms = list(_DMS.finditer(text))
    if len(dms) == 2:  # noqa: PLR2004 - latitude and longitude
        (first, first_ref), (second, second_ref) = (_dms_value(m) for m in dms)
        if first_ref in {"E", "W"} and second_ref in {"N", "S"}:
            first, second = second, first
        return _point(first, second)
    if match := _DECIMAL_PAIR.match(text):
        return _point(float(match[1]), float(match[2]))
    if match := _COMMA_DECIMAL_PAIR.match(text):
        return _point(float(match[1].replace(",", ".")), float(match[2].replace(",", ".")))
    raise GeoError("keine Koordinaten erkannt (z. B. „48.137, 11.575“)")


def distance_km(a: GeoPoint, b: GeoPoint) -> float:
    """Great-circle distance between two points in km (haversine)."""
    return haversine_km(a.latitude, a.longitude, b.latitude, b.longitude)


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance between two positions in km."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(min(1.0, math.sqrt(h)))
