"""Offline place names: boiling GeoNames down and looking up the nearest place."""

import io
import zipfile
from pathlib import Path

import pytest

from yamm.shared import geonames
from yamm.shared.geonames import (
    GpsSettings,
    PlaceIndex,
    boil_down,
    download,
    load_index,
    place_of,
    places_file,
)

#: cities1000.txt rows (19 columns, tab-separated)
CITIES = [
    "2867714\tMunich\tMunich\tMuenchen,München\t48.13743\t11.57549\tP\tPPLA\tDE\t\t02"
    "\t091\t09162\t09162000\t1260391\t\t524\tEurope/Berlin\t2023-10-12",
    "2950159\tBerlin\tBerlin\t\t52.52437\t13.41053\tP\tPPLC\tDE\t\t16"
    "\t00\t11000\t11000000\t3426354\t\t74\tEurope/Berlin\t2022-03-09",
    "2179537\tWellington\tWellington\t\t-41.28664\t174.77557\tP\tPPLC\tNZ\t\tG2"
    "\t\t\t\t381900\t\t25\tPacific/Auckland\t2022-08-30",
    "4034364\tApia\tApia\t\t-13.83333\t-171.76666\tP\tPPLC\tWS\t\t04"
    "\t\t\t\t40407\t\t2\tPacific/Apia\t2019-09-05",
    "broken line",
]
REGIONS = ["DE.02\tBavaria\tBavaria\t2951839", "DE.16\tLand Berlin\tLand Berlin\t2950157"]


@pytest.fixture
def index() -> PlaceIndex:
    return PlaceIndex.of_lines(boil_down(CITIES, geonames._regions(REGIONS)))


def test_boil_down_keeps_name_country_and_region(index: PlaceIndex) -> None:
    assert len(index) == 4
    assert index.names[:2] == ["Munich", "Berlin"]
    assert index.regions[:2] == ["Bavaria", "Land Berlin"]
    assert index.regions[2] == ""  # no region of that code


def test_nearest_place(index: PlaceIndex) -> None:
    place = index.nearest(48.2, 11.6)
    assert place is not None
    assert (place.name, place.country_code, place.region) == ("Munich", "DE", "Bavaria")
    assert place.distance_km == pytest.approx(7.2, abs=0.5)
    assert index.nearest(50.3, 12.5) is None  # more than 50 km from both
    assert index.nearest(50.3, 12.5, max_km=300).name == "Munich"  # type: ignore[union-attr]


def test_nearest_place_across_the_date_line() -> None:
    index = PlaceIndex.of_lines(["-16.0\t179.9\tEast\tFJ\t\t1\n", "-16.0\t-179.9\tWest\tFJ\t\t1\n"])
    place = index.nearest(-16.0, -179.95)
    assert place is not None and place.name == "West"
    place = index.nearest(-16.0, 179.99)
    assert place is not None and place.name == "East"


def test_settings_from_config(tmp_path: Path) -> None:
    config = {"CacheDir": str(tmp_path / "cache"), "Gps": {"TileUrl": "https://t/{z}/{x}/{y}"}}
    settings = GpsSettings.from_config(config)
    assert settings.geonames_dir == tmp_path / "cache" / "geonames"
    assert settings.tile_url == "https://t/{z}/{x}/{y}"
    own = GpsSettings.from_config({"Gps": {"GeoNamesDir": str(tmp_path / "geo")}})
    assert own.geonames_dir == tmp_path / "geo"


def test_download_and_lookup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("cities1000.txt", "\n".join(CITIES))
    served = {
        geonames.DOWNLOAD_URL + geonames.REGIONS_FILE: "\n".join(REGIONS).encode(),
        geonames.DOWNLOAD_URL + geonames.CITIES_FILE: archive.getvalue(),
    }
    monkeypatch.setattr(geonames, "_fetch", served.__getitem__)
    directory = tmp_path / "geonames"
    assert load_index(directory) is None
    assert place_of(directory, 48.2, 11.6) is None  # no data yet: no name, no error
    assert download(directory) == 4
    assert places_file(directory).is_file()
    place = place_of(directory, 52.5, 13.4)
    assert place is not None and place.name == "Berlin"
    assert len(load_index(directory) or []) == 4


def test_failed_download_keeps_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(url: str) -> bytes:
        raise OSError("offline")

    monkeypatch.setattr(geonames, "_fetch", fail)
    with pytest.raises(geonames.GeoNamesError):
        download(tmp_path / "geonames")
    assert not places_file(tmp_path / "geonames").exists()
