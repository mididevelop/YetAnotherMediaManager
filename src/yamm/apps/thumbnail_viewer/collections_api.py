"""Collections (``/api/catalog/collections``): saved filters and albums.

A saved filter finds its images anew each time, an album lists them in an order of its
own (``specs/alben.md``). Album images are read through the catalog's lists
(``/api/catalog/images?collection=<id>&order=album``).
"""

from collections.abc import Generator
from contextlib import contextmanager

from fastapi import APIRouter, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.thumbnail_viewer.albums import (
    AlbumNotFoundError,
    AlbumSort,
    add_to_album,
    album_sizes,
    create_album,
    move_in_album,
    sort_album,
    take_from_album,
)
from yamm.apps.thumbnail_viewer.deps import SessionDep
from yamm.apps.thumbnail_viewer.models import COLLECTION_ALBUM, CatalogCollection
from yamm.apps.thumbnail_viewer.saved_filters import (
    CollectionError,
    CollectionExistsError,
    Unset,
    delete_collection,
    list_collections,
    save_collection,
    update_collection,
)
from yamm.apps.thumbnail_viewer.schemas import (
    AlbumAddOut,
    AlbumImagesRequest,
    AlbumMove,
    AlbumSortRequest,
    CollectionCreate,
    CollectionOut,
    CollectionUpdate,
)

router = APIRouter(prefix="/api/catalog/collections", tags=["collections"])


def _out(collection: CatalogCollection, sizes: dict[int, int]) -> CollectionOut:
    album = collection.kind == COLLECTION_ALBUM
    return CollectionOut(
        id=collection.id,
        name=collection.name,
        kind="album" if album else "filter",
        images=sizes.get(collection.id, 0) if album else None,
        filter=collection.filter,
        slideshow=collection.slideshow,
        updated_at=collection.updated_at,
    )


async def _one(session: AsyncSession, collection: CatalogCollection) -> CollectionOut:
    return _out(collection, await album_sizes(session))


@contextmanager
def _collection_errors() -> Generator[None]:
    """Translate collection exceptions into HTTP errors."""
    try:
        yield
    except AlbumNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown collection") from exc
    except CollectionExistsError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except CollectionError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc


@router.get("")
async def collections(session: SessionDep) -> list[CollectionOut]:
    """Return the saved filters and albums, ordered by name."""
    sizes = await album_sizes(session)
    return [_out(c, sizes) for c in await list_collections(session)]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_collection(body: CollectionCreate, session: SessionDep) -> CollectionOut:
    """Save a filter or an album (``image_ids``) under a name.

    Answers 409 if the name exists; ``overwrite`` replaces a filter by a filter.
    """
    with _collection_errors():
        if body.filter is None:
            collection = await create_album(session, body.name, body.image_ids or [])
        else:
            collection, _ = await save_collection(
                session, body.name, body.filter, overwrite=body.overwrite
            )
    return await _one(session, collection)


@router.patch("/{collection_id}")
async def change_collection(
    collection_id: int, body: CollectionUpdate, session: SessionDep
) -> CollectionOut:
    """Rename a collection, replace a saved filter and/or the slideshow settings."""
    slideshow = body.slideshow if "slideshow" in body.model_fields_set else Unset.UNSET
    with _collection_errors():
        collection = await update_collection(
            session, collection_id, name=body.name, filter_=body.filter, slideshow=slideshow
        )
    if collection is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown collection")
    return await _one(session, collection)


@router.delete("/{collection_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_collection(collection_id: int, session: SessionDep) -> None:
    """Delete a saved filter or an album; the images stay."""
    if not await delete_collection(session, collection_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown collection")


@router.post("/{collection_id}/images")
async def add_images(
    collection_id: int, body: AlbumImagesRequest, session: SessionDep
) -> AlbumAddOut:
    """Append images to an album; those it has already keep their place."""
    with _collection_errors():
        album, result = await add_to_album(session, collection_id, body.image_ids)
    return AlbumAddOut(
        collection=await _one(session, album), added=result.added, present=result.present
    )


@router.post("/{collection_id}/images/remove")
async def take_images(
    collection_id: int, body: AlbumImagesRequest, session: SessionDep
) -> CollectionOut:
    """Take images out of an album; they stay in the catalog."""
    with _collection_errors():
        album = await take_from_album(session, collection_id, body.image_ids)
    return await _one(session, album)


@router.post("/{collection_id}/move")
async def move_images(collection_id: int, body: AlbumMove, session: SessionDep) -> CollectionOut:
    """Move images of an album before another one of it, or to its end."""
    with _collection_errors():
        album = await move_in_album(session, collection_id, body.image_ids, body.before_id)
    return await _one(session, album)


@router.post("/{collection_id}/sort")
async def sort_images(
    collection_id: int, body: AlbumSortRequest, session: SessionDep
) -> CollectionOut:
    """Write the order of an album anew: by name, by capture time or reversed."""
    with _collection_errors():
        album = await sort_album(session, collection_id, AlbumSort(body.by))
    return await _one(session, album)
