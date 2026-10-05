"""End-to-end API test against the real database with a deterministic fake CNN."""

import asyncio
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from yamm.apps.duplicate_viewer.api import create_app
from yamm.apps.duplicate_viewer.models import EMBEDDING_DIM
from yamm.apps.duplicate_viewer.settings import DuplicateViewerSettings
from yamm.initdb import create_schema
from yamm.shared.database import DatabaseSettings

from .test_duplicate_db import URL

np = pytest.importorskip("numpy")


class FakeCNN:
    """Files sharing the first letter of their name get identical embeddings."""

    def encode_images(self, image_dir: Path, recursive: bool = False) -> dict[str, object]:
        files = sorted(p for p in image_dir.rglob("*.png"))
        return {str(p.relative_to(image_dir)): self._vec(p.name[0]) for p in files}

    @staticmethod
    def _vec(letter: str) -> object:
        vec = np.zeros(EMBEDDING_DIM, dtype=np.float32)
        vec[ord(letter) % EMBEDDING_DIM] = 1.0
        return vec

    def find_duplicates(self, encoding_map: dict[str, object], **_: object) -> dict:
        return {
            name: [
                (other, 1.0)
                for other, v in encoding_map.items()
                if other != name and (v == vec).all()
            ]
            for name, vec in encoding_map.items()
        }


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    db = DatabaseSettings(url=URL)
    try:
        asyncio.run(create_schema(db))
    except OSError as exc:
        pytest.skip(f"database not reachable: {exc}")
    root = tmp_path / "pics"
    (root / "sub").mkdir(parents=True)
    Image.new("RGB", (64, 48), "red").save(root / "a1.png")
    Image.new("RGB", (32, 24), "red").save(root / "sub" / "a2.png")
    Image.new("RGB", (64, 48), "blue").save(root / "b1.png")
    settings = DuplicateViewerSettings(
        database=db,
        roots=(root,),
        cache_dir=tmp_path / "cache",
        trash_dir=tmp_path / "trash",
    )
    with TestClient(create_app(settings, cnn_factory=FakeCNN)) as c:  # type: ignore[arg-type]
        c.root = root  # type: ignore[attr-defined]
        yield c
        # remove rows written by this test
        for p in ("a1.png", "sub/a2.png", "b1.png"):
            c.post("/api/trash", json={"paths": [str(root / p)]})


def _wait(client: TestClient, job_id: str) -> dict:
    for _ in range(200):
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["status"] in {"done", "failed"}:
            return job
        time.sleep(0.02)
    raise AssertionError("job did not finish")


def test_scan_lookup_thumbnail_and_trash(client: TestClient) -> None:
    root: Path = client.root  # type: ignore[attr-defined]

    started = client.post("/api/scan", json={"folder": str(root)})
    assert started.status_code == 202
    job = _wait(client, started.json()["id"])
    assert job["status"] == "done", job["error"]
    result = job["result"]
    assert result["image_count"] == 3
    (group,) = result["groups"]
    assert [f["name"] for f in group] == ["a1.png", "a2.png"]  # larger image first

    matches = client.get("/api/duplicates", params={"path": str(root / "a1.png")}).json()
    assert [m["file"]["name"] for m in matches] == ["a2.png"]

    thumb = client.get("/api/thumbnail", params={"path": str(root / "a1.png"), "size": 64})
    assert thumb.status_code == 200 and thumb.headers["content-type"] == "image/webp"

    trashed = client.post("/api/trash", json={"paths": [str(root / "sub" / "a2.png")]}).json()
    assert list(trashed["moved"]) == [str(root / "sub" / "a2.png")]
    assert not (root / "sub" / "a2.png").exists()
    matches = client.get("/api/duplicates", params={"path": str(root / "a1.png")}).json()
    assert matches == []


def test_paths_outside_roots_are_rejected(client: TestClient) -> None:
    assert client.get("/api/image", params={"path": "/etc/passwd"}).status_code == 403
    assert client.post("/api/scan", json={"folder": "/etc"}).status_code == 403
