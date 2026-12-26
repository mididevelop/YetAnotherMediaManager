"""Positions: EXIF degrees, XMP and ISO 6709 forms, typed coordinates (no database)."""

from pathlib import Path

import pytest
from PIL import Image, TiffImagePlugin

from yamm.shared.exif import ExifInfo, exif_gps, read_exif, read_location
from yamm.shared.geo import (
    GeoError,
    GeoPoint,
    altitude_of,
    distance_km,
    from_dms,
    from_iso6709,
    from_xmp_altitude,
    from_xmp_coordinate,
    parse_point,
    point_or_none,
    xmp_altitude,
    xmp_coordinate,
)

R = TiffImagePlugin.IFDRational


def test_from_dms() -> None:
    assert from_dms((R(48), R(8), R(132, 10)), "N") == pytest.approx(48.137)
    assert from_dms((48, 8, 13.2), b"S\x00") == pytest.approx(-48.137)
    assert from_dms((R(11), R(345, 10)), "W") == pytest.approx(-11.575)  # minutes only
    assert from_dms(48.137) == pytest.approx(48.137)
    assert from_dms((R(0, 0), R(0), R(0)), "N") is None  # 0/0: not written
    assert from_dms(None) is None
    assert from_dms(()) is None


def test_altitude_of() -> None:
    assert altitude_of(R(5205, 10), 0) == pytest.approx(520.5)
    assert altitude_of(R(12), b"\x01") == -12  # below sea level
    assert altitude_of(None) is None


def test_point_or_none() -> None:
    assert point_or_none(48.13712345678, 11.5, 520.04) == GeoPoint(48.1371235, 11.5, 520.0)
    assert point_or_none(0.0, 0.0) is None  # cameras without a fix
    assert point_or_none(91.0, 0.5) is None
    assert point_or_none(float("nan"), 1.0) is None
    assert point_or_none(48.0, None) is None
    assert point_or_none(48.0, 11.0, float("nan")) == GeoPoint(48.0, 11.0)
    with pytest.raises(GeoError):
        GeoPoint(10.0, 181.0)


def test_xmp_coordinates_round_trip() -> None:
    assert xmp_coordinate(48.137, latitude=True) == "48,8.22000000N"
    assert xmp_coordinate(-11.575, latitude=False) == "11,34.50000000W"
    assert from_xmp_coordinate("48,8.22N") == pytest.approx(48.137)
    assert from_xmp_coordinate("11,34,30W") == pytest.approx(-11.575)
    assert from_xmp_coordinate("nonsense") is None
    assert xmp_altitude(-3.5) == ("350/100", "1")
    assert from_xmp_altitude("350/100", "1") == -3.5
    assert from_xmp_altitude("520", None) == 520
    assert from_xmp_altitude("1/0", "0") is None


def test_iso6709() -> None:
    assert from_iso6709("+48.1371+011.5754+520.000/") == GeoPoint(48.1371, 11.5754, 520.0)
    assert from_iso6709("-33.8688+151.2093/") == GeoPoint(-33.8688, 151.2093)
    assert from_iso6709("") is None
    assert from_iso6709("somewhere") is None


@pytest.mark.parametrize(
    "text",
    [
        "48.137, 11.575",
        "48.137 11.575",
        "48,137 11,575",
        "48,137; 11,575",
        "48°8'13.2\"N 11°34'30\"E",
        "48° 8′ 13.2″ N, 11° 34′ 30″ O",
        "11°34'30\"E 48°8'13.2\"N",  # longitude first
        "https://www.google.com/maps/@48.137,11.575,15z",
        "https://maps.google.com/?q=48.137,11.575",
        "https://www.openstreetmap.org/?mlat=48.137&mlon=11.575#map=15/48.137/11.575",
        "geo:48.137,11.575",
    ],
)
def test_parse_point(text: str) -> None:
    point = parse_point(text)
    assert (point.latitude, point.longitude) == pytest.approx((48.137, 11.575))


def test_parse_point_south_west_and_errors() -> None:
    assert parse_point("-33.86, -70.65") == GeoPoint(-33.86, -70.65)
    assert parse_point("33°51'S 70°39'W").latitude < 0
    for bad in ("", "München", "95.0, 10.0", "48.1"):
        with pytest.raises(GeoError):
            parse_point(bad)


def test_distance_km() -> None:
    munich, berlin = GeoPoint(48.137, 11.575), GeoPoint(52.52, 13.405)
    assert distance_km(munich, berlin) == pytest.approx(504, abs=2)


def _gps_photo(path: Path) -> None:
    exif = Image.Exif()
    gps = exif.get_ifd(0x8825)
    gps[1], gps[2] = "N", (R(48), R(8), R(132, 10))
    gps[3], gps[4] = "E", (R(11), R(34), R(30))
    gps[5], gps[6] = b"\x00", R(5200, 10)
    Image.new("RGB", (8, 8)).save(path, exif=exif)


def test_exif_gps(tmp_path: Path) -> None:
    path = tmp_path / "gps.jpg"
    _gps_photo(path)
    with Image.open(path) as img:
        fields = exif_gps(img)
    assert fields == {
        "gps_latitude": pytest.approx(48.137),
        "gps_longitude": pytest.approx(11.575),
        "gps_altitude": 520.0,
    }
    assert read_exif(path).location == GeoPoint(48.137, 11.575, 520.0)
    assert read_location(path) == GeoPoint(48.137, 11.575, 520.0)


def test_exif_without_gps(tmp_path: Path) -> None:
    path = tmp_path / "plain.jpg"
    Image.new("RGB", (8, 8)).save(path)
    with Image.open(path) as img:
        assert set(exif_gps(img).values()) == {None}
    assert read_location(path) is None
    assert ExifInfo().location is None
    assert read_location(tmp_path / "doc.pdf") is None
