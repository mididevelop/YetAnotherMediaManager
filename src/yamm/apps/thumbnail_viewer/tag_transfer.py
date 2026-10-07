"""Copy the tag tree of one catalog into another (tags only, no image assignments).

Tags are matched by their full path, case-insensitively per level like everywhere in
YAMM (``beach|Sunset`` joins an existing ``Beach``). The transfer is additive: existing
tags of the target are never renamed, changed or deleted; new tags get the name and
synonyms of the source. Excluded tags are left out one by one: a kept tag below an
excluded one still gets that level as a plain structure level (without synonyms).
Darktable's automatic ``darktable|…`` tags are never copied.
"""

from collections.abc import Awaitable, Callable, Collection, Iterable
from dataclasses import dataclass, field

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.darktable_manager.tags import is_internal
from yamm.apps.thumbnail_viewer.hierarchy import rebuild_hierarchy
from yamm.apps.thumbnail_viewer.models import CatalogImageTag, CatalogTag
from yamm.shared.catalogs import CatalogError, CatalogManager
from yamm.shared.database import create_engine


@dataclass(frozen=True, slots=True)
class SourceTag:
    """A tag of the source catalog."""

    path: str
    synonyms: tuple[str, ...] = ()
    #: images tagged with exactly this tag in the source catalog
    images: int = 0

    @property
    def name(self) -> str:
        """Return the last level of the path."""
        return self.path.rpartition("|")[2]

    @property
    def depth(self) -> int:
        """Return the level (0: top level)."""
        return self.path.count("|")


@dataclass(frozen=True, slots=True)
class PreviewTag:
    """A source tag and whether the target catalog has it already."""

    tag: SourceTag
    exists: bool


@dataclass(slots=True)
class TransferResult:
    """What a transfer did."""

    #: paths of the tags created in the target (structure levels included)
    created: list[str] = field(default_factory=list)
    #: kept source tags the target had already
    existing: int = 0
    #: source tags left out
    excluded: int = 0


async def source_tags(session: AsyncSession) -> list[SourceTag]:
    """Return the tags of a catalog with their image counts, sorted by path."""
    rows = await session.execute(
        select(CatalogTag.path, CatalogTag.synonyms, func.count(CatalogImageTag.image_id))
        .outerjoin(CatalogImageTag, CatalogImageTag.tag_id == CatalogTag.id)
        .group_by(CatalogTag.id)
    )
    tags = [
        SourceTag(path, tuple(synonyms or ()), images)
        for path, synonyms, images in rows
        if not is_internal(path.casefold())
    ]
    return sorted(tags, key=lambda t: t.path.casefold())


async def _target_paths(session: AsyncSession) -> dict[str, str]:
    """Return the target's tag paths by their lower-case form."""
    paths = await session.scalars(select(CatalogTag.path))
    return {path.casefold(): path for path in paths}


async def preview(source: AsyncSession, target: AsyncSession) -> list[PreviewTag]:
    """Return the source tags, each marked whether the target has it already."""
    existing = await _target_paths(target)
    return [PreviewTag(tag, tag.path.casefold() in existing) for tag in await source_tags(source)]


def with_subtrees(tags: Iterable[SourceTag], roots: Collection[str]) -> set[str]:
    """Return the paths of ``roots`` and of all tags below them (for ``--skip``)."""
    wanted = {root.casefold() for root in roots}
    return {
        tag.path
        for tag in tags
        if (path := tag.path.casefold()) in wanted
        or any(path.startswith(f"{root}|") for root in wanted)
    }


async def transfer(
    source: AsyncSession, target: AsyncSession, exclude: Collection[str] = ()
) -> TransferResult:
    """Create the source tags missing in the target, except ``exclude`` (see module doc).

    The caller commits ``target``.
    """
    excluded = {path.casefold() for path in exclude}
    tags = await source_tags(source)
    kept = [tag for tag in tags if tag.path.casefold() not in excluded]
    synonyms = {tag.path.casefold(): list(tag.synonyms) for tag in kept}
    actual = await _target_paths(target)
    result = TransferResult(excluded=len(tags) - len(kept))
    rows: list[dict[str, object]] = []
    for tag in sorted(kept, key=lambda t: (t.depth, t.path.casefold())):
        if tag.path.casefold() in actual:
            result.existing += 1
            continue
        resolved = ""
        for depth, part in enumerate(tag.path.split("|")):
            candidate = f"{resolved}|{part}" if resolved else part
            if (known := actual.get(candidate.casefold())) is not None:
                resolved = known
                continue
            actual[candidate.casefold()] = resolved = candidate
            rows.append(
                {
                    "path": candidate,
                    "name": part,
                    "depth": depth,
                    "user_created": True,
                    # a level that was excluded itself becomes a plain structure level
                    "synonyms": synonyms.get(candidate.casefold(), []),
                }
            )
            result.created.append(candidate)
    if rows:
        await target.execute(insert(CatalogTag), rows)
        await rebuild_hierarchy(target)
    return result


# --- between two catalogs (each its own database) -------------------------------------------


async def _between[T](
    catalogs: CatalogManager,
    source: str,
    target: str,
    work: Callable[[AsyncSession, AsyncSession], Awaitable[T]],
) -> T:
    source_db = (await catalogs.find(source)).database
    target_db = (await catalogs.find(target)).database
    if source_db == target_db:
        raise CatalogError("source and target are the same catalog")
    src = create_engine(catalogs.settings.settings_for(source_db))
    dst = create_engine(catalogs.settings.settings_for(target_db))
    try:
        async with AsyncSession(src) as s, AsyncSession(dst, expire_on_commit=False) as t:
            result = await work(s, t)
            await t.commit()
            return result
    finally:
        await src.dispose()
        await dst.dispose()


async def preview_between(catalogs: CatalogManager, source: str, target: str) -> list[PreviewTag]:
    """Return :func:`preview` for two catalogs (names or databases)."""
    return await _between(catalogs, source, target, preview)


async def transfer_between(
    catalogs: CatalogManager, source: str, target: str, exclude: Collection[str] = ()
) -> TransferResult:
    """Run :func:`transfer` from catalog ``source`` into ``target`` and commit."""
    return await _between(catalogs, source, target, lambda s, t: transfer(s, t, exclude))
