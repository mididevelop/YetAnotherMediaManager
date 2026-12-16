"""Create, rename, delete and assign tags of the catalog.

YAMM owns all tags after the Darktable import: imported and own tags are equal, every
tag can be renamed or deleted and every assignment removed. New tags are matched
case-insensitively against existing ones per hierarchy level, so typing
``beach|Sunset`` reuses ``Beach`` and creates ``Beach|Sunset``.

A tag can have synonyms (``Terrasse``: ``Veranda``, ``terrace``): other words for the
same thing, each belonging to one tag only. Typing a synonym as a new top-level tag
gives the tag it belongs to. Merging a tag into another one moves its images, sub-tags
and proposals over and keeps its name as a synonym of the remaining tag.
"""

import re
from collections.abc import Sequence

from sqlalchemy import delete, func, literal, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.captioner.models import TagProposal
from yamm.apps.darktable_manager.tags import INTERNAL_PREFIX
from yamm.apps.name_tagger.models import CatalogArtist, CatalogName, CatalogNameTag
from yamm.apps.thumbnail_viewer.hierarchy import rebuild_hierarchy
from yamm.apps.thumbnail_viewer.models import (
    SOURCE_USER,
    CatalogImage,
    CatalogImageTag,
    CatalogTag,
    CatalogTagClosure,
)
from yamm.shared.database import affected_rows, table_of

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


def normalize_synonym(raw: str) -> str:
    """Trim and collapse whitespace of one synonym; it is a single level (no ``|``)."""
    word = _SPACES.sub(" ", raw).strip()
    if not word:
        raise TaggingError("empty synonym")
    if "|" in word:
        raise TaggingError(f"a synonym must not contain '|': {raw!r}")
    if len(word) > MAX_PART_LENGTH:
        raise TaggingError(f"synonym longer than {MAX_PART_LENGTH}: {raw!r}")
    return word


def _merge_words(name: str, *groups: Sequence[str]) -> list[str]:
    """Return the words of ``groups`` in order, without repeats (ignoring case) or ``name``."""
    seen = {name.casefold()}
    words: list[str] = []
    for word in (w for group in groups for w in group):
        if word.casefold() not in seen:
            seen.add(word.casefold())
            words.append(word)
    return words


async def synonym_owners(session: AsyncSession) -> dict[str, CatalogTag]:
    """Map every synonym (case-folded) to the tag it belongs to."""
    tags = await session.scalars(
        select(CatalogTag).where(func.cardinality(CatalogTag.synonyms) > 0)
    )
    return {word.casefold(): tag for tag in tags for word in tag.synonyms}


async def set_synonyms(session: AsyncSession, tag_id: int, raw: Sequence[str]) -> CatalogTag:
    """Replace the synonyms of a tag.

    A synonym may belong to one tag only and must not be the name of another tag (merge
    the two tags instead). Repeats and the tag's own name are dropped.
    """
    tag = await _get_tag(session, tag_id)
    words = _merge_words(tag.name, [normalize_synonym(w) for w in raw])
    owners = await synonym_owners(session)
    for word in words:
        owner = owners.get(word.casefold())
        if owner is not None and owner.id != tag.id:
            raise TaggingError(f"{word!r} is already a synonym of {owner.path!r}")
    if words:
        named = await session.scalar(
            select(CatalogTag.path)
            .where(
                func.lower(CatalogTag.name).in_([w.casefold() for w in words]),
                CatalogTag.id != tag.id,
            )
            .limit(1)
        )
        if named is not None:
            raise TaggingError(f"tag {named!r} exists: merge it instead of adding a synonym")
    tag.synonyms = words
    await session.flush()
    return tag


async def ensure_tags(session: AsyncSession, raw_paths: Sequence[str]) -> list[CatalogTag]:
    """Return the tags for ``raw_paths``, creating missing levels as YAMM tags.

    A single-level path that is no tag but a synonym gives the tag it belongs to.
    """
    created = False
    result: list[CatalogTag] = []
    for raw in raw_paths:
        path = normalize_path(raw)
        if "|" not in path and await _find(session, path) is None:
            owner = (await synonym_owners(session)).get(path.casefold())
            if owner is not None:
                result.append(owner)
                continue
        resolved = ""
        tag: CatalogTag | None = None
        for depth, part in enumerate(path.split("|")):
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


async def _children(session: AsyncSession, tag: CatalogTag) -> list[CatalogTag]:
    return list(await session.scalars(select(CatalogTag).where(CatalogTag.parent_id == tag.id)))


async def _merge(session: AsyncSession, source: CatalogTag, target: CatalogTag) -> None:
    """Move everything of ``source`` to ``target`` and delete ``source``.

    Sub-tags move below ``target``; one named like a sub-tag of ``target`` is merged
    into it. ``parent_id`` must be current on entry and is stale afterwards.
    """
    theirs = {k.name.casefold(): k for k in await _children(session, target) if k.id != source.id}
    for kid in await _children(session, source):
        if (match := theirs.get(kid.name.casefold())) is not None:
            await _merge(session, kid, match)
            continue
        new_path = f"{target.path}|{kid.name}"
        subtree = await session.scalars(
            select(CatalogTag).where(
                (CatalogTag.path == kid.path)
                | CatalogTag.path.startswith(f"{kid.path}|", autoescape=True)
            )
        )
        old_path = kid.path
        for node in subtree:
            node.path = new_path + node.path[len(old_path) :]
            node.depth = node.path.count("|")
        kid.parent_id = target.id  # deleting ``source`` would cascade to it otherwise
    await session.flush()
    # the target keeps its own artist row (cover, pin); without one it takes the source's
    for model in (CatalogImageTag, TagProposal, CatalogNameTag, CatalogArtist):
        table = table_of(model)
        keys = [c.name for c in table.primary_key.columns]
        others = [c for c in table.columns if c.name != "tag_id"]
        await session.execute(
            insert(model)
            .from_select(
                ["tag_id", *(c.name for c in others)],
                select(literal(target.id), *others).where(table.c.tag_id == source.id),
            )
            .on_conflict_do_nothing(index_elements=keys)
        )
    target.synonyms = _merge_words(target.name, target.synonyms, [source.name], source.synonyms)
    await session.execute(
        update(CatalogName).where(CatalogName.tag_id == source.id).values(tag_id=target.id)
    )
    darktable_id = source.darktable_id
    await session.execute(delete(CatalogTag).where(CatalogTag.id == source.id))
    if target.darktable_id is None and darktable_id is not None:
        # a later Darktable import finds the remaining tag for the merged one
        target.darktable_id = darktable_id
    await session.flush()


async def merge_tag(session: AsyncSession, source_id: int, target_id: int) -> CatalogTag:
    """Merge tag ``source_id`` into ``target_id``; ``source``'s name becomes a synonym.

    Its images, sub-tags and proposals go over to the target (merging sub-tags of the
    same name); a tag cannot be merged into itself or one of its sub-tags.
    """
    source = await _get_tag(session, source_id)
    target = await _get_tag(session, target_id)
    inner = source.path.casefold()
    outer = target.path.casefold()
    if outer == inner or outer.startswith(f"{inner}|"):
        raise TaggingError(f"cannot merge {source.path!r} into itself or a sub-tag of it")
    await _merge(session, source, target)
    await rebuild_hierarchy(session)
    await session.refresh(target)
    return target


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
    return affected_rows(result)
