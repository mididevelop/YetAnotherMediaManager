"""Place names of positions, offline from GeoNames (``specs/gps.md``).

``cities1000`` (places of at least 1000 people, about 160 000) and the region names
(``admin1CodesASCII``) are downloaded once into ``<Gps> GeoNamesDir`` and boiled down to
``places.tsv``; after that every lookup runs in memory and no position leaves the
machine. The places lie in a grid of 1° cells; the nearest one within
:data:`MAX_DISTANCE_KM` names the position. Data: GeoNames, CC BY 4.0.
"""

import argparse
import io
import math
import os
import threading
import urllib.request
import zipfile
from collections import defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final, Self

from yamm.shared.cli import friendly_errors
from yamm.shared.config import load_default_config, resolve_path
from yamm.shared.geo import haversine_km
from yamm.shared.logging import get_logger

log = get_logger(__name__)

DOWNLOAD_URL: Final = "https://download.geonames.org/export/dump/"
CITIES_FILE: Final = "cities1000.zip"
REGIONS_FILE: Final = "admin1CodesASCII.txt"
#: the boiled-down places: latitude, longitude, name, country code, region, population
PLACES_FILE: Final = "places.tsv"
ATTRIBUTION: Final = "Ortsnamen: GeoNames (CC BY 4.0)"
#: a place farther away names nothing (open sea, wilderness)
MAX_DISTANCE_KM: Final = 50.0
_KM_PER_DEGREE: Final = 111.2
_TIMEOUT: Final = 120

DEFAULT_TILE_URL: Final = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
DEFAULT_TILE_ATTRIBUTION: Final = (
    '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>-Mitwirkende'
)
DEFAULT_GEONAMES_DIR: Final = Path("var/cache/geonames")


@dataclass(frozen=True, slots=True)
class GpsSettings:
    """Map tiles and place names (``<Gps>`` section)."""

    #: where the GeoNames data lies
    geonames_dir: Path = DEFAULT_GEONAMES_DIR
    #: Leaflet tile URL; the browser loads the tiles from there
    tile_url: str = DEFAULT_TILE_URL
    #: shown on the map (HTML, as the tile server asks for)
    tile_attribution: str = DEFAULT_TILE_ATTRIBUTION

    @classmethod
    def from_config(cls, config: dict[str, Any]) -> Self:
        """Build settings from ``<Gps>``: ``GeoNamesDir``, ``TileUrl``, ``TileAttribution``.

        ``GeoNamesDir`` defaults to ``<CacheDir>/geonames``.
        """
        section: dict[str, Any] = config.get("Gps", {})
        if directory := section.get("GeoNamesDir"):
            geonames_dir = resolve_path(config, directory)
        elif cache_dir := config.get("CacheDir"):
            geonames_dir = resolve_path(config, cache_dir) / "geonames"
        else:
            geonames_dir = resolve_path(config, DEFAULT_GEONAMES_DIR)
        return cls(
            geonames_dir=geonames_dir,
            tile_url=str(section.get("TileUrl", DEFAULT_TILE_URL)),
            tile_attribution=str(section.get("TileAttribution", DEFAULT_TILE_ATTRIBUTION)),
        )


class GeoNamesError(OSError):
    """The GeoNames data cannot be downloaded or read."""


@dataclass(frozen=True, slots=True)
class Place:
    """The place nearest to a position."""

    name: str
    #: ISO 3166 country code (``DE``)
    country_code: str
    #: first-level region (``Bavaria``; ``None``: unknown)
    region: str | None
    #: distance of the position to the place in km
    distance_km: float


# --- preparing the data ------------------------------------------------------------------


def _regions(lines: Iterable[str]) -> dict[str, str]:
    """``DE.02`` → ``Bavaria`` (``admin1CodesASCII.txt``)."""
    regions: dict[str, str] = {}
    for line in lines:
        parts = line.rstrip("\n").split("\t")
        if len(parts) >= 2 and parts[0]:  # noqa: PLR2004 - code and name
            regions[parts[0]] = parts[1]
    return regions


def boil_down(cities: Iterable[str], regions: dict[str, str]) -> Iterator[str]:
    """Yield the lines of :data:`PLACES_FILE` from the lines of ``cities1000.txt``."""
    for line in cities:
        parts = line.rstrip("\n").split("\t")
        if len(parts) < 15:  # noqa: PLR2004 - GeoNames has 19 columns
            continue
        name, lat, lon, country, admin1, population = (
            parts[1],
            parts[4],
            parts[5],
            parts[8],
            parts[10],
            parts[14],
        )
        if not name or not country:
            continue
        region = regions.get(f"{country}.{admin1}", "")
        yield f"{lat}\t{lon}\t{name}\t{country}\t{region}\t{population or 0}\n"


def _fetch(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "YAMM"})  # noqa: S310 - https
    with urllib.request.urlopen(request, timeout=_TIMEOUT) as response:  # noqa: S310
        return response.read()


def download(directory: Path, base_url: str = DOWNLOAD_URL) -> int:
    """Download the GeoNames places into ``directory``; return their number (blocking).

    Only :data:`PLACES_FILE` is kept; it is replaced atomically.
    """
    try:
        regions = _regions(_fetch(base_url + REGIONS_FILE).decode("utf-8").splitlines())
        with zipfile.ZipFile(io.BytesIO(_fetch(base_url + CITIES_FILE))) as archive:
            name = next(n for n in archive.namelist() if n.endswith(".txt"))
            text = archive.read(name).decode("utf-8")
    except (OSError, StopIteration, zipfile.BadZipFile, UnicodeDecodeError) as exc:
        raise GeoNamesError(f"GeoNames download failed: {exc}") from exc
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / PLACES_FILE
    tmp = target.with_name(f".{PLACES_FILE}.{os.getpid()}.tmp")
    lines = list(boil_down(text.splitlines(), regions))
    try:
        tmp.write_text("".join(lines), encoding="utf-8")
        tmp.replace(target)
    finally:
        tmp.unlink(missing_ok=True)
    _CACHE.clear()
    log.info("GeoNames: %d places written to %s", len(lines), target)
    return len(lines)


# --- looking up --------------------------------------------------------------------------


@dataclass(slots=True)
class PlaceIndex:
    """The places in a grid of 1° cells."""

    latitudes: list[float] = field(default_factory=list)
    longitudes: list[float] = field(default_factory=list)
    names: list[str] = field(default_factory=list)
    countries: list[str] = field(default_factory=list)
    regions: list[str] = field(default_factory=list)
    cells: dict[tuple[int, int], list[int]] = field(default_factory=lambda: defaultdict(list))

    def __len__(self) -> int:
        """Return the number of places."""
        return len(self.names)

    @classmethod
    def of_lines(cls, lines: Iterable[str]) -> Self:
        """Build the index of :data:`PLACES_FILE` lines (bad lines are skipped)."""
        index = cls()
        for line in lines:
            parts = line.rstrip("\n").split("\t")
            try:
                lat, lon = float(parts[0]), float(parts[1])
                name, country, region = parts[2], parts[3], parts[4]
            except IndexError, ValueError:
                continue
            index.cells[(math.floor(lat), math.floor(lon))].append(len(index.names))
            index.latitudes.append(lat)
            index.longitudes.append(lon)
            index.names.append(name)
            index.countries.append(country)
            index.regions.append(region)
        return index

    def _candidates(self, lat: float, lon: float, radius_km: float) -> Iterator[int]:
        dlat = radius_km / _KM_PER_DEGREE
        cos = math.cos(math.radians(min(abs(lat), 89.0)))
        dlon = min(180.0, radius_km / (_KM_PER_DEGREE * cos))
        lon_cells = range(math.floor(lon - dlon), math.floor(lon + dlon) + 1)
        for cell_lat in range(math.floor(lat - dlat), math.floor(lat + dlat) + 1):
            for cell_lon in lon_cells:
                wrapped = (cell_lon + 180) % 360 - 180  # across the date line
                yield from self.cells.get((cell_lat, wrapped), ())

    def nearest(self, lat: float, lon: float, max_km: float = MAX_DISTANCE_KM) -> Place | None:
        """Return the place nearest to the position within ``max_km`` (``None``: none)."""
        best, best_km = -1, max_km
        for i in self._candidates(lat, lon, max_km):
            km = haversine_km(lat, lon, self.latitudes[i], self.longitudes[i])
            if km <= best_km:
                best, best_km = i, km
        if best < 0:
            return None
        return Place(
            self.names[best],
            self.countries[best],
            self.regions[best] or None,
            round(best_km, 2),
        )


#: loaded indexes by file (and its modification time)
_CACHE: dict[tuple[Path, float], PlaceIndex] = {}
_LOCK = threading.Lock()


def places_file(directory: Path) -> Path:
    """Return the file of the boiled-down places in ``directory``."""
    return directory / PLACES_FILE


def load_index(directory: Path) -> PlaceIndex | None:
    """Return the place index of ``directory`` (``None``: not downloaded; blocking)."""
    path = places_file(directory)
    try:
        key = (path, path.stat().st_mtime)
    except OSError:
        return None
    with _LOCK:
        if (index := _CACHE.get(key)) is None:
            with path.open(encoding="utf-8") as lines:
                index = PlaceIndex.of_lines(lines)
            _CACHE.clear()
            _CACHE[key] = index
            log.info("GeoNames: %d places loaded", len(index))
        return index


def place_of(directory: Path, lat: float, lon: float) -> Place | None:
    """Return the place nearest to the position (``None``: none near, or no data)."""
    index = load_index(directory)
    return index.nearest(lat, lon) if index is not None else None


@friendly_errors
def main(argv: list[str] | None = None) -> None:
    """``yamm-geonames``: download the place names or look up a position."""
    parser = argparse.ArgumentParser(description=main.__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("download", help="download GeoNames cities1000 (about 10 MB)")
    look = sub.add_parser("lookup", help="name the place nearest to LAT LON")
    look.add_argument("lat", type=float)
    look.add_argument("lon", type=float)
    args = parser.parse_args(argv)
    settings = GpsSettings.from_config(load_default_config())
    if args.command == "download":
        count = download(settings.geonames_dir)
        print(f"{count} Orte nach {places_file(settings.geonames_dir)} geschrieben")
        return
    if load_index(settings.geonames_dir) is None:
        raise SystemExit("keine GeoNames-Daten: yamm-geonames download")
    place = place_of(settings.geonames_dir, args.lat, args.lon)
    if place is None:
        print("kein Ort in der Nähe")
        return
    region = f", {place.region}" if place.region else ""
    print(f"{place.name}{region} ({place.country_code}), {place.distance_km} km")
