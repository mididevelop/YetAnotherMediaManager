"""Edit the metadata of catalog images: rating, reject flag and color labels."""

from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.darktable_manager.models import ColorLabel
from yamm.apps.thumbnail_viewer.models import CatalogImage
from yamm.apps.thumbnail_viewer.tagging import TaggingError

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
