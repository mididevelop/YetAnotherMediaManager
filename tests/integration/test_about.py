"""``/api/about`` against the test database, and its model cache lookups."""

from dataclasses import replace
from pathlib import Path

import httpx2

from yamm import __version__
from yamm.apps.captioner.settings import CaptionSettings
from yamm.apps.semantic_search.settings import SearchSettings
from yamm.apps.thumbnail_viewer import api as tv_api
from yamm.apps.thumbnail_viewer.about_api import hf_revision
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.apps.upscaler import UpscalerSettings
from yamm.shared.database import DatabaseSettings

COMMIT = "0123456789abcdef0123456789abcdef01234567"


def _downloaded(model_dir: Path, model: str) -> None:
    ref = model_dir / f"models--{model.replace('/', '--')}" / "refs"
    ref.mkdir(parents=True)
    (ref / "main").write_text(COMMIT)


def test_hf_revision(tmp_path: Path) -> None:
    assert hf_revision(tmp_path, "org/model") is None
    _downloaded(tmp_path, "org/model")
    assert hf_revision(tmp_path, "org/model") == COMMIT


async def test_about_names_versions_and_models(
    test_database: DatabaseSettings, tmp_path: Path
) -> None:
    models = tmp_path / "hf"
    _downloaded(models, "org/captioner")
    settings = ThumbnailViewerSettings(
        database=test_database,
        roots=(tmp_path,),
        cache_dir=tmp_path / "cache",
        trash_dir=tmp_path / "trash",
        upscaler=UpscalerSettings(section={"Model": "my-model"}, output_dir=tmp_path / "up"),
    )
    settings = replace(
        settings,
        captions=CaptionSettings(model="org/captioner", model_dir=models),
        search=SearchSettings(model="org/search", model_dir=models),
    )
    app = tv_api.create_app(settings)
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://t") as client:
        answer = await client.get("/api/about")
    assert answer.status_code == 200, answer.text
    about = answer.json()
    assert about["version"] == __version__
    assert about["database"]["server"] and about["database"]["pgvector"]
    assert about["database"]["schema_revision"]
    by_key = {m["key"]: m for m in about["models"]}
    assert list(by_key) == ["captions", "search", "duplicates", "upscale"]
    assert by_key["captions"]["model"] == "org/captioner"
    assert by_key["captions"]["revision"] == COMMIT
    assert by_key["search"]["revision"] is None  # not downloaded
    assert by_key["upscale"]["model"] == "my-model"
    libraries = {lib["name"]: lib["version"] for lib in about["libraries"]}
    assert libraries["fastapi"] and libraries["sqlalchemy"]
