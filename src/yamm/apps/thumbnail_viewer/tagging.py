"""Create, rename, delete and assign tags of the catalog.

YAMM owns all tags after the Darktable import: imported and own tags are equal, every
tag can be renamed or deleted and every assignment removed. New tags are matched
case-insensitively against existing ones per hierarchy level, so typing
``beach|Sunset`` reuses ``Beach`` and creates ``Beach|Sunset``.
"""

import re
from collections.abc import Sequence

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.darktable_manager.tags import INTERNAL_PREFIX
from yamm.apps.thumbnail_viewer.hierarchy import rebuild_hierarchy
from yamm.apps.thumbnail_viewer.models import (
    SOURCE_USER,
    CatalogImage,
    CatalogImageTag,
    CatalogTag,
    CatalogTagClosure,
)

MAX_PART_LENGTH = 100
MAX_DEPTH = 8
_SPACES = re.compile(r"\s+")


class TaggingError(ValueError):
    """Invalid tag name or request."""


class TagNotFoundError(LookupError):
    """Unknown tag id."""


def normalize_path(raw: str) -> str:
    """Trim every level, collapse whitespace and validate a ``parent|child`` path."""
    parts = [_SPACES.sub(" ", part).strip() for part in raw.split("|")]
    if not parts or any(not part for part in parts):
        raise TaggingError(f"invalid tag {raw!r}: empty level")
    if len(parts) > MAX_DEPTH:
        raise TaggingError(f"invalid tag {raw!r}: more than {MAX_DEPTH} levels")
    if any(len(part) > MAX_PART_LENGTH for part in parts):
        raise TaggingError(f"invalid tag {raw!r}: level longer than {MAX_PART_LENGTH}")
    path = "|".join(parts)
    if path.casefold() == "darktable" or path.casefold().startswith(INTERNAL_PREFIX):
        raise TaggingError("the darktable|… namespace is reserved")
    return path


async def _find(session: AsyncSession, path: str) -> CatalogTag | None:
    return await session.scalar(
        select(CatalogTag).where(func.lower(CatalogTag.path) == path.casefold()).limit(1)
    )


async def ensure_tags(session: AsyncSession, raw_paths: Sequence[str]) -> list[CatalogTag]:
    """Return the tags for ``raw_paths``, creating missing levels as YAMM tags."""
    created = False
    result: list[CatalogTag] = []
    for raw in raw_paths:
        resolved = ""
        tag: CatalogTag | None = None
        for depth, part in enumerate(normalize_path(raw).split("|")):
            candidate = f"{resolved}|{part}" if resolved else part
            tag = await _find(session, candidate)
            if tag is None:
                tag = CatalogTag(
                    path=candidate, name=part, depth=depth, user_created=True, synonyms=[]
                )
                session.add(tag)
                await session.flush()
                created = True
            resolved = tag.path
        assert tag is not None
        result.append(tag)
    if created:
        await rebuild_hierarchy(session)
        for tag in result:
            await session.refresh(tag)
    return result


async def _get_tag(session: AsyncSession, tag_id: int) -> CatalogTag:
    tag = await session.get(CatalogTag, tag_id)
    if tag is None:
        raise TagNotFoundError(f"unknown tag {tag_id}")
    return tag


async def rename_tag(session: AsyncSession, tag_id: int, new_name: str) -> CatalogTag:
    """Rename one level of a tag; its sub-tags move along."""
    tag = await _get_tag(session, tag_id)
    name = normalize_path(new_name)
    if "|" in name:
        raise TaggingError("a tag name must not contain '|'")
    parent = tag.path.rpartition("|")[0]
    new_path = f"{parent}|{name}" if parent else name
    existing = await _find(session, new_path)
    if existing is not None and existing.id != tag.id:
        raise TaggingError(f"tag {existing.path!r} already exists")

    old_path = tag.path
    subtree = await session.scalars(
        select(CatalogTag).where(
            (CatalogTag.path == old_path)
            | CatalogTag.path.startswith(f"{old_path}|", autoescape=True)
        )
    )
    for node in subtree:
        node.path = new_path + node.path[len(old_path) :]
    tag.name = name
    await session.flush()
    await rebuild_hierarchy(session)
    await session.refresh(tag)
    return tag


async def delete_tag(session: AsyncSession, tag_id: int) -> int:
    """Delete a tag with its sub-tags and assignments; return the number of tags."""
    await _get_tag(session, tag_id)
    count = await session.scalar(
        select(func.count()).where(CatalogTagClosure.ancestor_id == tag_id)
    )
    await session.execute(delete(CatalogTag).where(CatalogTag.id == tag_id))  # cascades
    await rebuild_hierarchy(session)
    return count or 0


async def _check_images(session: AsyncSession, image_ids: Sequence[int]) -> list[int]:
    ids = sorted(set(image_ids))
    if not ids:
        raise TaggingError("no images given")
    found = set(await session.scalars(select(CatalogImage.id).where(CatalogImage.id.in_(ids))))
    if missing := [i for i in ids if i not in found]:
        raise TaggingError(f"unknown images: {missing[:10]}")
    return ids


async def assign_tags(
    session: AsyncSession, image_ids: Sequence[int], raw_paths: Sequence[str]
) -> list[CatalogTag]:
    """Assign tags (created if needed) to images."""
    ids = await _check_images(session, image_ids)
    tags = await ensure_tags(session, raw_paths)
    rows = [{"image_id": i, "tag_id": t.id, "source": SOURCE_USER} for i in ids for t in tags]
    if rows:
        await session.execute(insert(CatalogImageTag).on_conflict_do_nothing(), rows)
    return tags


async def unassign_tags(
    session: AsyncSession, image_ids: Sequence[int], tag_ids: Sequence[int]
) -> int:
    """Remove assignments, imported or own; returns the number removed."""
    ids = await _check_images(session, image_ids)
    result = await session.execute(
        delete(CatalogImageTag).where(
            CatalogImageTag.image_id.in_(ids),
            CatalogImageTag.tag_id.in_(list(tag_ids)),
        )
    )
    return result.rowcount or 0
