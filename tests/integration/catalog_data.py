"""Fill the catalog inside the rolled-back test transaction."""

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.prompt_manager.models import Prompt, PromptFavorite, PromptImage
from yamm.apps.thumbnail_viewer.darktable_import import (
    DarktableData,
    ImportReport,
    import_darktable,
)
from yamm.apps.thumbnail_viewer.models import (
    CatalogImage,
    CatalogImageTag,
    CatalogSeries,
    CatalogTag,
    CatalogTagClosure,
)


async def clear_catalog(session: AsyncSession) -> None:
    tables = (PromptImage, Prompt, PromptFavorite)
    for table in (*tables, CatalogSeries, CatalogImageTag, CatalogTagClosure, CatalogTag):
        await session.execute(delete(table))
    await session.execute(delete(CatalogImage))


async def load_catalog(session: AsyncSession, data: DarktableData) -> ImportReport:
    """Empty the catalog, then import ``data`` (a first import: all tags are created)."""
    await clear_catalog(session)
    return await import_darktable(session, data)
