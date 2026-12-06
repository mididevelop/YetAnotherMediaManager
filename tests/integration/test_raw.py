"""Camera RAW files in the catalog: thumbnail and display copy of a RAW entry."""

from collections.abc import AsyncIterator
from pathlib import Path

import httpx2
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.thumbnail_viewer import api as tv_api
from yamm.apps.thumbnail_viewer.models import CatalogImage
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.apps.upscaler import UpscalerSettings
from yamm.shared.database import DatabaseSettings

from ..raw import make_dng, require_raw
from .catalog_data import clear_catalog


@pytest.fixture
async def client(
    session: AsyncSession, tmp_path: Path, test_database: DatabaseSettings
) -> AsyncIterator[httpx2.AsyncClient]:
    require_raw()
    await clear_catalog(session)
    root = tmp_path / "media"
    root.mkdir()
    app = tv_api.create_app(
        ThumbnailViewerSettings(
            database=test_database,
            roots=(root,),
            cache_dir=tmp_path / "cache",
            trash_dir=tmp_path / "trash",
            upscaler=UpscalerSettings(output_dir=tmp_path / "up"),
        )
    )

    async def same_session() -> AsyncIterator[AsyncSession]:
        yield session

    app.dependency_overrides[tv_api.get_session] = same_session
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://t") as c:
        c.root = root  # type: ignore[attr-defined]
        yield c
    await app.state.yamm.context.engine.dispose()


async def _add(session: AsyncSession, path: Path) -> int:
    """Add a catalog entry for ``path`` as the Darktable import leaves one."""
    image = CatalogImage(
        path=str(path), source_path=str(path), folder=str(path.parent), filename=path.name
    )
    session.add(image)
    await session.commit()
    return image.id


async def test_raw_entry_gets_thumbnail_and_display_copy(
    client: httpx2.AsyncClient, session: AsyncSession
) -> None:
    root: Path = client.root  # type: ignore[attr-defined]
    path = make_dng(root / "IMG_0042.DNG", size=(64, 48), preview=(64, 48))
    image_id = await _add(session, path)

    thumb = await client.get(f"/api/catalog/images/{image_id}/thumbnail", params={"size": 256})
    assert thumb.status_code == 200 and thumb.headers["content-type"] == "image/webp"

    url = f"/api/catalog/images/{image_id}/file"
    shown = await client.get(url, params={"display": True})
    assert shown.status_code == 200 and shown.headers["content-type"] == "image/webp"
    original = await client.get(url)
    assert original.content == path.read_bytes()  # the RAW file itself, e.g. to download
