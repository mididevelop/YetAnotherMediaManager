from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image, TiffImagePlugin

from tests.db import UNUSED_DATABASE
from yamm.apps.thumbnail_viewer.api import create_app
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.apps.upscaler import UpscalerSettings


@pytest.fixture
def root(tmp_path: Path) -> Path:
    root = tmp_path / "pics"
    (root / "2024" / "urlaub").mkdir(parents=True)
    Image.new("RGB", (40, 30), "red").save(root / "2024" / "a.png")
    Image.new("RGB", (20, 10), "blue").save(root / "2024" / "B.jpg")
    return root


@pytest.fixture
def client(root: Path, tmp_path: Path) -> TestClient:
    settings = ThumbnailViewerSettings(
        database=UNUSED_DATABASE,
        roots=(root,),
        cache_dir=tmp_path / "cache",
        upscaler=UpscalerSettings(output_dir=tmp_path / "upscaled"),
    )
    return TestClient(create_app(settings))


def test_dirs_lists_roots_then_children(client: TestClient, root: Path) -> None:
    (top,) = client.get("/api/dirs").json()
    assert top == {"path": str(root), "name": str(root), "image_count": 0, "has_children": True}

    (year,) = client.get("/api/dirs", params={"path": top["path"]}).json()
    assert (year["name"], year["image_count"], year["has_children"]) == ("2024", 2, True)


def test_images_and_thumbnail(client: TestClient, root: Path) -> None:
    files = client.get("/api/images", params={"path": str(root / "2024")}).json()
    assert [(f["name"], f["width"], f["height"]) for f in files] == [
        ("a.png", 40, 30),
        ("B.jpg", 20, 10),
    ]

    thumb = client.get("/api/thumbnail", params={"path": files[0]["path"], "size": 32})
    assert thumb.status_code == 200 and thumb.headers["content-type"] == "image/webp"


def test_exif_of_an_image(client: TestClient, root: Path) -> None:
    exif = Image.Exif()
    exif[0x010F] = "Canon"
    exif[0x0110] = "EOS R5"
    ifd = exif.get_ifd(0x8769)
    ifd[36867] = "2024:07:14 18:30:05"
    ifd[0x829A] = TiffImagePlugin.IFDRational(1, 500)
    ifd[0x829D] = TiffImagePlugin.IFDRational(28, 10)
    ifd[0x8827] = 400
    ifd[0x920A] = TiffImagePlugin.IFDRational(85, 1)
    ifd[0xA434] = "RF 85mm F2"
    photo = root / "2024" / "photo.jpg"
    Image.new("RGB", (30, 20)).save(photo, exif=exif)

    assert client.get("/api/exif", params={"path": str(photo)}).json() == {
        "taken_at": "2024-07-14T18:30:05",
        "camera_maker": "Canon",
        "camera_model": "EOS R5",
        "lens": "RF 85mm F2",
        "exposure_time": 0.002,
        "aperture": 2.8,
        "iso": 400,
        "focal_length": 85.0,
    }
    plain = client.get("/api/exif", params={"path": str(root / "2024" / "a.png")}).json()
    assert set(plain.values()) == {None}


@pytest.mark.parametrize("url", ["/api/dirs", "/api/images", "/api/image", "/api/exif"])
def test_outside_roots_forbidden(client: TestClient, url: str) -> None:
    assert client.get(url, params={"path": "/etc"}).status_code == 403
