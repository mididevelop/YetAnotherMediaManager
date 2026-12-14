"""Collections: store, rename and delete the UI's filter under a name.

The filter is kept as the UI sends it (JSON), so new filter fields need no migration; the
same goes for the slideshow settings a collection may have (``specs/diashow.md`` 8).
Names are unique regardless of case, also between filters and albums (:mod:`~.albums`).
"""

from collections.abc import Sequence
from enum import Enum
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.thumbnail_viewer.models import COLLECTION_FILTER, CatalogCollection

MAX_NAME = 200


class Unset(Enum):
    """Marks an argument that was not given (``None`` is a value of its own)."""

    UNSET = "unset"


class CollectionError(ValueError):
    """Invalid collection request."""


class CollectionExistsError(CollectionError):
    """Another collection already has this name."""


def clean_name(name: str) -> str:
    """Return the trimmed name; raise :class:`CollectionError` if it is unusable."""
    name = " ".join(name.split())
    if not name:
        raise CollectionError("name must not be empty")
    if len(name) > MAX_NAME:
        raise CollectionError(f"name longer than {MAX_NAME} characters")
    return name


async def list_collections(session: AsyncSession) -> Sequence[CatalogCollection]:
    """Return all collections ordered by name."""
    stmt = select(CatalogCollection).order_by(func.lower(CatalogCollection.name))
    return (await session.scalars(stmt)).all()


async def collection_by_name(session: AsyncSession, name: str) -> CatalogCollection | None:
    """Return the collection called ``name`` (regardless of case)."""
    return await session.scalar(
        select(CatalogCollection).where(func.lower(CatalogCollection.name) == name.lower())
    )


async def save_collection(
    session: AsyncSession, name: str, filter_: dict[str, Any], *, overwrite: bool = False
) -> tuple[CatalogCollection, bool]:
    """Store ``filter_`` as ``name``; return the collection and whether it is new.

    An existing filter of that name is replaced only with ``overwrite``; it keeps its
    slideshow settings. An album is never replaced.
    """
    name = clean_name(name)
    existing = await collection_by_name(session, name)
    if existing is not None:
        if not overwrite or existing.kind != COLLECTION_FILTER:
            raise CollectionExistsError(f"collection {existing.name!r} exists")
        existing.filter = filter_
        await session.commit()
        await session.refresh(existing)
        return existing, False
    collection = CatalogCollection(name=name, filter=filter_)
    session.add(collection)
    await session.commit()
    await session.refresh(collection)
    return collection, True


async def update_collection(
    session: AsyncSession,
    collection_id: int,
    *,
    name: str | None = None,
    filter_: dict[str, Any] | None = None,
    slideshow: dict[str, Any] | None | Unset = Unset.UNSET,
) -> CatalogCollection | None:
    """Rename a collection, replace its filter and/or its slideshow settings.

    ``slideshow=None`` removes the settings. Returns ``None`` if it does not exist.
    """
    collection = await session.get(CatalogCollection, collection_id)
    if collection is None:
        return None
    if name is not None:
        name = clean_name(name)
        other = await collection_by_name(session, name)
        if other is not None and other.id != collection.id:
            raise CollectionExistsError(f"collection {other.name!r} exists")
        collection.name = name
    if filter_ is not None:
        if collection.kind != COLLECTION_FILTER:
            raise CollectionError(f"album {collection.name!r} has no filter")
        collection.filter = filter_
    if not isinstance(slideshow, Unset):
        collection.slideshow = slideshow
    await session.commit()
    await session.refresh(collection)
    return collection


async def delete_collection(session: AsyncSession, collection_id: int) -> bool:
    """Delete a collection; ``False`` if it does not exist."""
    collection = await session.get(CatalogCollection, collection_id)
    if collection is None:
        return False
    await session.delete(collection)
    await session.commit()
    return True
