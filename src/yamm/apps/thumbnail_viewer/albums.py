"""Albums: collections that list their images in an order of their own (``specs/alben.md``).

An image can be in any number of albums, in each once. Positions may have gaps: an image
removed from the catalog leaves its place free, so taking the removal back
(:mod:`~.undo`) finds it again. Every change of the order numbers the album anew.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Final

from sqlalchemy import Integer, bindparam, delete, func, insert, select, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.thumbnail_viewer.catalog import (
    ImageFilter,
    MissingMode,
    SortOrder,
    matching_image_ids,
)
from yamm.apps.thumbnail_viewer.models import (
    COLLECTION_ALBUM,
    CatalogCollection,
    CatalogCollectionImage,
    CatalogImage,
)
from yamm.apps.thumbnail_viewer.saved_filters import (
    CollectionError,
    CollectionExistsError,
    clean_name,
    collection_by_name,
)

#: most images of one album (a change of the order writes all of them)
MAX_ALBUM: Final = 10_000


class AlbumNotFoundError(CollectionError):
    """There is no collection with this id."""


class AlbumSort(StrEnum):
    """How the order of a whole album can be written anew."""

    NAME = "name"
    TAKEN = "taken"
    REVERSE = "reverse"


@dataclass(frozen=True, slots=True)
class AddResult:
    """How many images an album got and how many of them it had already."""

    added: int
    present: int


async def _locked(session: AsyncSession, album_id: int) -> CatalogCollection:
    """Return the album, locked against changes from elsewhere until the commit."""
    album = await session.get(CatalogCollection, album_id, with_for_update=True)
    if album is None:
        raise AlbumNotFoundError(f"unknown collection {album_id}")
    if album.kind != COLLECTION_ALBUM:
        raise CollectionError(f"collection {album.name!r} is a saved filter, not an album")
    return album


async def album_ids(session: AsyncSession, album_id: int) -> list[int]:
    """Return the ids of all images of an album in its order."""
    return list(
        await session.scalars(
            select(CatalogCollectionImage.image_id)
            .where(CatalogCollectionImage.collection_id == album_id)
            .order_by(CatalogCollectionImage.pos, CatalogCollectionImage.image_id)
        )
    )


async def album_sizes(session: AsyncSession) -> dict[int, int]:
    """Return the number of images per album (empty albums are left out)."""
    rows = await session.execute(
        select(CatalogCollectionImage.collection_id, func.count()).group_by(
            CatalogCollectionImage.collection_id
        )
    )
    return {album_id: count for album_id, count in rows}


_RENUMBER = text(
    "UPDATE catalog_collection_images m SET pos = n.place - 1"
    " FROM unnest(:ids) WITH ORDINALITY AS n(image_id, place)"
    " WHERE m.collection_id = :album AND m.image_id = n.image_id AND m.pos <> n.place - 1"
).bindparams(bindparam("ids", type_=ARRAY(Integer)))


async def _write_order(session: AsyncSession, album_id: int, ids: Sequence[int]) -> None:
    await session.execute(_RENUMBER, {"album": album_id, "ids": list(ids)})


async def _append(session: AsyncSession, album_id: int, image_ids: Sequence[int]) -> AddResult:
    """Append the images the catalog has and the album has not (does not commit)."""
    wanted = list(dict.fromkeys(image_ids))
    known = set(await session.scalars(select(CatalogImage.id).where(CatalogImage.id.in_(wanted))))
    current = await album_ids(session, album_id)
    members = set(current)
    new = [i for i in wanted if i in known and i not in members]
    if len(current) + len(new) > MAX_ALBUM:
        raise CollectionError(f"Ein Album fasst höchstens {MAX_ALBUM} Bilder.")
    if new:
        last = await session.scalar(
            select(func.max(CatalogCollectionImage.pos)).where(
                CatalogCollectionImage.collection_id == album_id
            )
        )
        first = 0 if last is None else last + 1
        await session.execute(
            insert(CatalogCollectionImage),
            [
                {"collection_id": album_id, "image_id": image_id, "pos": pos}
                for pos, image_id in enumerate(new, first)
            ],
        )
    return AddResult(added=len(new), present=len(known & members))


async def create_album(
    session: AsyncSession, name: str, image_ids: Sequence[int] = ()
) -> CatalogCollection:
    """Create an album of ``image_ids`` in this order (commits)."""
    name = clean_name(name)
    existing = await collection_by_name(session, name)
    if existing is not None:
        raise CollectionExistsError(f"collection {existing.name!r} exists")
    album = CatalogCollection(name=name, kind=COLLECTION_ALBUM, filter={})
    session.add(album)
    await session.flush()
    await _append(session, album.id, image_ids)
    await session.commit()
    await session.refresh(album)
    return album


async def add_to_album(
    session: AsyncSession, album_id: int, image_ids: Sequence[int]
) -> tuple[CatalogCollection, AddResult]:
    """Append images; those the album has already keep their place (commits)."""
    album = await _locked(session, album_id)
    result = await _append(session, album_id, image_ids)
    await session.commit()
    return album, result


async def take_from_album(
    session: AsyncSession, album_id: int, image_ids: Sequence[int]
) -> CatalogCollection:
    """Take images out of an album; they stay in the catalog (commits)."""
    album = await _locked(session, album_id)
    await session.execute(
        delete(CatalogCollectionImage).where(
            CatalogCollectionImage.collection_id == album_id,
            CatalogCollectionImage.image_id.in_(set(image_ids)),
        )
    )
    await session.commit()
    return album


async def move_in_album(
    session: AsyncSession, album_id: int, image_ids: Sequence[int], before_id: int | None = None
) -> CatalogCollection:
    """Move images of an album before the image ``before_id`` (``None``: to the end; commits).

    The moved images keep their order among themselves.
    """
    album = await _locked(session, album_id)
    current = await album_ids(session, album_id)
    moved = set(image_ids)
    if not moved or not moved <= set(current):
        raise CollectionError(f"images are not all in album {album.name!r}")
    if before_id is not None and (before_id not in current or before_id in moved):
        raise CollectionError(f"image {before_id} is not a place in album {album.name!r}")
    rest = [i for i in current if i not in moved]
    at = len(rest) if before_id is None else rest.index(before_id)
    block = [i for i in current if i in moved]
    await _write_order(session, album_id, [*rest[:at], *block, *rest[at:]])
    await session.commit()
    return album


async def sort_album(session: AsyncSession, album_id: int, by: AlbumSort) -> CatalogCollection:
    """Write the order of the whole album anew (commits)."""
    album = await _locked(session, album_id)
    if by is AlbumSort.REVERSE:
        ids = (await album_ids(session, album_id))[::-1]
    else:
        everything = ImageFilter(
            collection_id=album_id, include_rejected=True, missing=MissingMode.SHOW
        )
        order = SortOrder.NAME if by is AlbumSort.NAME else SortOrder.TAKEN
        ids = await matching_image_ids(session, everything, limit=MAX_ALBUM, order=order)
    await _write_order(session, album_id, ids)
    await session.commit()
    return album
