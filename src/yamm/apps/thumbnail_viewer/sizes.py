"""File sizes in the catalog (``catalog_images.file_size``, ``specs/dateigroesse.md``).

The size is stored so the catalog can be filtered and sorted by it. The import and
everything that replaces a catalog file write it, the catalog check corrects it after
changes made outside YAMM. Images that were in the catalog before the column was get it
from a job when their catalog is opened (:func:`measure_files`).
"""

import asyncio
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from itertools import batched
from pathlib import Path
from typing import Final

from sqlalchemy import BigInteger, String, and_, column, select, update, values
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.sql import ColumnElement

from yamm.apps.thumbnail_viewer.models import CatalogImage
from yamm.shared.database import affected_rows, table_of
from yamm.shared.files import file_sizes
from yamm.shared.jobs import CancelToken

#: files measured between two commits
CHUNK: Final = 1000


@dataclass(slots=True)
class SizeProgress:
    """Live state of :func:`measure_files`."""

    total: int = 0
    checked: int = 0
    #: files that are not there (their images stay without a size)
    failed: int = 0


async def store_sizes(session: AsyncSession, sizes: Mapping[str, int]) -> int:
    """Store the sizes of the files at these paths; return the changed rows (caller commits)."""
    if not sizes:
        return 0
    table = table_of(CatalogImage)
    data = values(column("file", String), column("bytes", BigInteger), name="file_sizes").data(
        list(sizes.items())
    )
    result = await session.execute(
        update(table)
        .where(table.c.path == data.c.file, table.c.file_size.is_distinct_from(data.c.bytes))
        .values(file_size=data.c.bytes)
    )
    return affected_rows(result)


async def refresh_sizes(session: AsyncSession, paths: Iterable[Path | str]) -> int:
    """Measure the catalog files at ``paths`` again after they changed (caller commits)."""
    found = await asyncio.to_thread(file_sizes, [Path(p) for p in paths])
    await session.flush()  # rows just pointed to another file are found by their new path
    return await store_sizes(session, {str(path): size for path, size in found.items()})


def unsized() -> ColumnElement[bool]:
    """Match images whose file is there but was never measured."""
    return and_(CatalogImage.file_size.is_(None), CatalogImage.missing.is_(False))


async def any_unsized(session: AsyncSession) -> bool:
    """Whether :func:`measure_files` has something to do."""
    return bool(await session.scalar(select(select(1).where(unsized()).exists())))


async def measure_files(
    session_factory: async_sessionmaker[AsyncSession],
    progress: SizeProgress | None = None,
    cancel: CancelToken | None = None,
) -> SizeProgress:
    """Store the size of every catalog file that has none yet (committed in chunks)."""
    progress = progress or SizeProgress()
    async with session_factory() as session:
        paths = (
            await session.scalars(
                select(CatalogImage.path).where(unsized()).distinct().order_by(CatalogImage.path)
            )
        ).all()
    progress.total = len(paths)
    for chunk in batched(paths, CHUNK, strict=False):
        if cancel is not None:
            cancel.check()
        found = await asyncio.to_thread(file_sizes, [Path(p) for p in chunk])
        async with session_factory() as session:
            await store_sizes(session, {str(path): size for path, size in found.items()})
            await session.commit()
        progress.checked += len(chunk)
        progress.failed += len(chunk) - len(found)
    return progress
