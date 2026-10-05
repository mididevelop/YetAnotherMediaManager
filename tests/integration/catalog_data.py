"""Fill the catalog inside the rolled-back test transaction."""

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.thumbnail_viewer.darktable_import import (
    DarktableData,
    ImportReport,
    import_darktable,
)
from yamm.apps.thumbnail_viewer.models import (
    CatalogImage,
    CatalogImageTag,
    CatalogTag,
    CatalogTagClosure,
)


async def clear_catalog(session: AsyncSession) -> None:
    for table in (CatalogImageTag, CatalogTagClosure, CatalogTag, CatalogImage):
        await session.execute(delete(table))


async def load_catalog(session: AsyncSession, data: DarktableData) -> ImportReport:
    """Empty the catalog, then import ``data`` (a first import: all tags are created)."""
    await clear_catalog(session)
    return await import_darktable(session, data)
