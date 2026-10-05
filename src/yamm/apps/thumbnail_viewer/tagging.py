"""Create, rename, delete and assign tags inside YAMM (never written to Darktable).

Rules:
* New tags are matched case-insensitively against existing ones per hierarchy level, so
  typing ``beach|Sunset`` reuses Darktable's ``Beach`` and creates ``Beach|Sunset``.
* Only tags whose whole subtree is unknown to Darktable can be renamed or deleted.
* Only YAMM assignments (``source = 'user'``) can be removed; Darktable's stay.
"""

import re
from collections.abc import Sequence

from sqlalchemy import delete, exists, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.darktable_manager.tags import INTERNAL_PREFIX
from yamm.apps.thumbnail_viewer.models import (
    SOURCE_USER,
    CatalogImage,
    CatalogImageTag,
    CatalogTag,
    CatalogTagClosure,
)
from yamm.apps.thumbnail_viewer.sync import rebuild_hierarchy

MAX_PART_LENGTH = 100
MAX_DEPTH = 8
_SPACES = re.compile(r"\s+")


class TaggingError(ValueError):
    """Invalid tag name or request."""


class TagLockedError(PermissionError):
    """The tag (or one of its sub-tags) is managed by Darktable."""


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


async def _editable_tag(session: AsyncSession, tag_id: int) -> CatalogTag:
    """Return the tag if neither it nor a sub-tag is known to Darktable."""
    tag = await session.get(CatalogTag, tag_id)
    if tag is None:
        raise TagNotFoundError(f"unknown tag {tag_id}")
    managed = await session.scalar(
        select(
            exists()
            .where(CatalogTagClosure.ancestor_id == tag_id)
            .where(CatalogTagClosure.descendant_id == CatalogTag.id)
            .where(CatalogTag.darktable_id.is_not(None))
        )
    )
    if managed:
        raise TagLockedError(f"tag {tag.path!r} is managed by Darktable")
    return tag


async def rename_tag(session: AsyncSession, tag_id: int, new_name: str) -> CatalogTag:
    """Rename one level of a YAMM tag; its sub-tags move along."""
    tag = await _editable_tag(session, tag_id)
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
    """Delete a YAMM tag with its sub-tags and assignments; return the number of tags."""
    await _editable_tag(session, tag_id)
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
    """Assign tags (created if needed) to images as YAMM assignments."""
    ids = await _check_images(session, image_ids)
    tags = await ensure_tags(session, raw_paths)
    rows = [{"image_id": i, "tag_id": t.id, "source": SOURCE_USER} for i in ids for t in tags]
    if rows:
        await session.execute(insert(CatalogImageTag).on_conflict_do_nothing(), rows)
    return tags


async def unassign_tags(
    session: AsyncSession, image_ids: Sequence[int], tag_ids: Sequence[int]
) -> int:
    """Remove YAMM assignments; Darktable's are left alone. Returns the number removed."""
    ids = await _check_images(session, image_ids)
    result = await session.execute(
        delete(CatalogImageTag).where(
            CatalogImageTag.image_id.in_(ids),
            CatalogImageTag.tag_id.in_(list(tag_ids)),
            CatalogImageTag.source == SOURCE_USER,
        )
    )
    return result.rowcount or 0
