"""Edit the metadata of catalog images: rating, reject flag and color labels.

Also pastes metadata copied from one image onto others (Darktable's metadata
copy/paste): rating, reject flag, color labels and tags, each optionally.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.darktable_manager.models import ColorLabel
from yamm.apps.thumbnail_viewer.catalog import tags_of_images
from yamm.apps.thumbnail_viewer.models import CatalogImage, CatalogTag
from yamm.apps.thumbnail_viewer.tagging import TaggingError, assign_tags, unassign_tags

MAX_RATING = 5
LABELS = frozenset(int(c) for c in ColorLabel)


@dataclass(frozen=True, slots=True)
class ImageEdit:
    """Changes for a set of images; ``None``/empty fields stay as they are."""

    rating: int | None = None
    rejected: bool | None = None
    add_labels: tuple[int, ...] = ()
    remove_labels: tuple[int, ...] = ()

    def validate(self) -> None:
        """Raise :class:`TaggingError` for out-of-range values or an empty edit."""
        if self.rating is not None and not 0 <= self.rating <= MAX_RATING:
            raise TaggingError(f"rating must be 0-{MAX_RATING}")
        if unknown := (set(self.add_labels) | set(self.remove_labels)) - LABELS:
            raise TaggingError(f"unknown color labels: {sorted(unknown)}")
        if self == ImageEdit():
            raise TaggingError("nothing to change")


@dataclass(frozen=True, slots=True)
class ImageMeta:
    """The editable metadata of one image after an edit."""

    rating: int
    rejected: bool
    color_labels: list[int]


async def edit_images(
    session: AsyncSession, image_ids: Sequence[int], edit: ImageEdit
) -> dict[int, ImageMeta]:
    """Apply ``edit`` to the images; return their new metadata by id."""
    edit.validate()
    ids = sorted(set(image_ids))
    if not ids:
        raise TaggingError("no images given")
    rows = await session.execute(
        select(
            CatalogImage.id, CatalogImage.rating, CatalogImage.rejected, CatalogImage.color_labels
        ).where(CatalogImage.id.in_(ids))
    )
    result: dict[int, ImageMeta] = {}
    for image_id, rating, rejected, labels in rows:
        new_labels = (set(labels) | set(edit.add_labels)) - set(edit.remove_labels)
        result[image_id] = ImageMeta(
            rating=rating if edit.rating is None else edit.rating,
            rejected=rejected if edit.rejected is None else edit.rejected,
            color_labels=sorted(new_labels),
        )
    if missing := [i for i in ids if i not in result]:
        raise TaggingError(f"unknown images: {missing[:10]}")
    await session.execute(
        update(CatalogImage),
        [
            {
                "id": image_id,
                "rating": meta.rating,
                "rejected": meta.rejected,
                "color_labels": meta.color_labels,
            }
            for image_id, meta in result.items()
        ],
    )
    return result


@dataclass(frozen=True, slots=True)
class MetadataPaste:
    """Copied metadata to paste; ``None`` parts are not pasted.

    With ``replace`` the color labels and tags of the targets become exactly the copied
    ones; otherwise they are added to what the targets have (Darktable's "append").
    """

    rating: int | None = None
    rejected: bool | None = None
    color_labels: tuple[int, ...] | None = None
    tags: tuple[str, ...] | None = None
    replace: bool = False

    def is_empty(self) -> bool:
        """Whether nothing would be pasted."""
        parts = (self.rating, self.rejected, self.color_labels, self.tags)
        return all(part is None for part in parts)


async def paste_metadata(
    session: AsyncSession, image_ids: Sequence[int], paste: MetadataPaste
) -> dict[int, ImageMeta]:
    """Paste copied metadata onto the images (caller commits); return their new metadata."""
    if paste.is_empty():
        raise TaggingError("nothing to paste")
    labels = paste.color_labels
    others = sorted(LABELS - set(labels)) if labels is not None and paste.replace else []
    edit = ImageEdit(
        rating=paste.rating,
        rejected=paste.rejected,
        add_labels=tuple(labels or ()),
        remove_labels=tuple(others),
    )
    if edit != ImageEdit():
        result = await edit_images(session, image_ids, edit)
    else:
        result = await _current_meta(session, image_ids)
    if paste.tags is not None:
        if paste.replace:
            # drop every tag of the targets that is not among the copied ones
            wanted = {t.casefold() for t in paste.tags}
            current = await tags_of_images(session, list(result))
            paths = {p for tags in current.values() for p in tags.all if p.casefold() not in wanted}
            if paths:
                stmt = select(CatalogTag.id).where(CatalogTag.path.in_(paths))
                await unassign_tags(session, list(result), list(await session.scalars(stmt)))
        if paste.tags:
            await assign_tags(session, list(result), paste.tags)
    return result


async def _current_meta(session: AsyncSession, image_ids: Sequence[int]) -> dict[int, ImageMeta]:
    ids = sorted(set(image_ids))
    if not ids:
        raise TaggingError("no images given")
    rows = await session.execute(
        select(
            CatalogImage.id, CatalogImage.rating, CatalogImage.rejected, CatalogImage.color_labels
        ).where(CatalogImage.id.in_(ids))
    )
    result = {i: ImageMeta(r, rej, sorted(lab)) for i, r, rej, lab in rows}
    if missing := [i for i in ids if i not in result]:
        raise TaggingError(f"unknown images: {missing[:10]}")
    return result
