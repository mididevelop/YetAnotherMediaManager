import pytest
from fastapi.testclient import TestClient

from tests.db import UNUSED_DATABASE
from yamm.apps.thumbnail_viewer.api import create_app
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings


def test_health() -> None:
    app = create_app(ThumbnailViewerSettings(database=UNUSED_DATABASE))
    assert TestClient(app).get("/api/health").json() == {"status": "ok"}


def test_version_is_the_installed_package_version() -> None:
    from importlib.metadata import version

    app = create_app(ThumbnailViewerSettings(database=UNUSED_DATABASE))
    assert TestClient(app).get("/api/version").json() == {"version": version("yamm")}


def test_index_html_is_revalidated_but_bundles_may_be_cached() -> None:
    from yamm.apps.thumbnail_viewer.api import FRONTEND_DIST

    if not (FRONTEND_DIST / "index.html").is_file():
        pytest.skip("frontend not built")
    client = TestClient(create_app(ThumbnailViewerSettings(database=UNUSED_DATABASE)))
    index = client.get("/")
    assert index.status_code == 200 and index.headers["cache-control"] == "no-cache"
    bundle = next(p for p in index.text.split('"') if p.startswith("/assets/"))
    assert "cache-control" not in client.get(bundle).headers


def test_describe_filter() -> None:
    from datetime import datetime

    from yamm.apps.thumbnail_viewer.filters import describe_filter
    from yamm.apps.thumbnail_viewer.schemas import FilterIn

    assert describe_filter(FilterIn()) == "Katalog: alle Ordner"
    f = FilterIn(
        folder="/pics",
        recursive=True,
        tags=["a", "b"],
        match="any",
        min_rating=3,
        rejected=True,
        colors=[0, 4],
        filename="fox",
        taken_from=datetime(2025, 1, 1),
        taken_to=datetime(2025, 2, 1),  # exclusive: the last day is 31 January
        camera="X100",
        has_prompt=False,
    )
    assert describe_filter(f) == (
        "Katalog: /pics · Tags: a | b · ★ ≥ 3 · mit abgelehnten · Farben: Rot | Lila · "
        "Datei: fox · Datum: 2025-01-01 – 2025-01-31 · Kamera: X100 · ohne Prompt"
    )
    assert describe_filter(FilterIn(rating_op="eq")) == "Katalog: alle Ordner · ★ = 0"
    shots = FilterIn(
        focal_from=24,
        focal_to=70,
        aperture_to=4,
        iso_from=800,
        exposure_from=1 / 250,
        exposure_to=2,
    )
    assert describe_filter(shots) == (
        "Katalog: alle Ordner · Brennweite: 24 mm – 70 mm · Blende: ≤ f/4 · ISO: ≥ 800 · "
        "Belichtung: 1/250 s – 2 s"
    )
    sizes = FilterIn(size_from=50 * 1024**2, size_to=3 * 1024**3 // 2)
    assert describe_filter(sizes) == "Katalog: alle Ordner · Dateigröße: 50 MB – 1.5 GB"
    assert describe_filter(FilterIn(untagged=True)) == "Katalog: alle Ordner · ohne Tags"
