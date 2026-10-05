"""Derived tag structure: ``parent_id`` and the closure table, computed from tag paths."""

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.darktable_manager.tags import ancestors
from yamm.apps.thumbnail_viewer.models import CatalogTag, CatalogTagClosure


async def rebuild_hierarchy(session: AsyncSession) -> dict[str, int]:
    """Recompute ``parent_id`` and the closure table from the paths of *all* tags.

    Returns the tag id per path.
    """
    ids: dict[str, int] = dict(
        (await session.execute(select(CatalogTag.path, CatalogTag.id))).all()
    )
    if ids:
        await session.execute(
            update(CatalogTag),
            [
                {"id": tid, "parent_id": ids.get(path.rpartition("|")[0])}
                for path, tid in ids.items()
            ],
        )
    await session.execute(delete(CatalogTagClosure))
    closure = [
        {"ancestor_id": ids[a], "descendant_id": tid, "depth": len(chain) - 1 - i}
        for path, tid in ids.items()
        for chain in [[*ancestors(path), path]]
        for i, a in enumerate(chain)
        if a in ids
    ]
    if closure:
        await session.execute(insert(CatalogTagClosure), closure)
    return ids
