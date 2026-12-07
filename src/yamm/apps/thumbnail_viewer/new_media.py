"""New catalog files made from catalog images (joined GIFs, videos from images).

The result lies next to the first source image, or below the upscaler's output folder when
the catalog protects its files, under a free name; once imported it can take over the
fields and tags of the first source image.
"""

from pathlib import Path

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from yamm.apps.thumbnail_viewer.deps import AppState
from yamm.apps.thumbnail_viewer.models import SOURCE_USER, CatalogImage, CatalogImageTag

#: tried one after the other when the name is taken (``name``, ``name2``, ...)
MAX_NAMES = 1000
#: fields of the first source image the new image inherits
INHERITED = (
    "rating",
    "rejected",
    "color_labels",
    "title",
    "description",
    "creator",
    "publisher",
    "rights",
    "notes",
)


class NewMediaError(OSError):
    """A new file has no free name or did not make it into the catalog."""


def target_folder(state: AppState, first: Path) -> Path:
    """Return the folder of a new file made from ``first`` and other catalog images."""
    return state.settings.upscaler.output_dir if state.catalog.protect_files else first.parent


def free_target(folder: Path, stem: str, suffix: str) -> Path:
    """Return the first free path ``folder/stem<n>suffix`` (``n`` empty, then 2, 3, ...)."""
    for number in range(1, MAX_NAMES):
        candidate = folder / f"{stem}{'' if number == 1 else number}{suffix}"
        if not candidate.exists():
            return candidate
    raise NewMediaError("kein freier Dateiname")


async def new_image_id(factory: async_sessionmaker[AsyncSession], path: Path) -> int:
    """Return the id of the catalog image of ``path`` (just imported)."""
    async with factory() as session:
        image_id = await session.scalar(
            select(CatalogImage.id).where(CatalogImage.path == str(path))
        )
    if image_id is None:
        raise NewMediaError(f"{path.name}: nicht in den Katalog aufgenommen")
    return image_id


async def inherit(
    factory: async_sessionmaker[AsyncSession], source_id: int, target_path: Path
) -> int:
    """Give the image of ``target_path`` the tags and fields of ``source_id``; return its id."""
    async with factory() as session:
        new = await session.scalar(
            select(CatalogImage).where(CatalogImage.path == str(target_path))
        )
        source = await session.get(CatalogImage, source_id)
        if new is None:
            raise NewMediaError(f"{target_path.name}: nicht in den Katalog aufgenommen")
        if source is not None:
            for field in INHERITED:
                value = getattr(source, field)
                setattr(new, field, list(value) if isinstance(value, list) else value)
            tag_ids = (
                await session.scalars(
                    select(CatalogImageTag.tag_id).where(CatalogImageTag.image_id == source_id)
                )
            ).all()
            if tag_ids:
                await session.execute(
                    insert(CatalogImageTag).on_conflict_do_nothing(),
                    [{"image_id": new.id, "tag_id": t, "source": SOURCE_USER} for t in tag_ids],
                )
        await session.commit()
        return new.id
