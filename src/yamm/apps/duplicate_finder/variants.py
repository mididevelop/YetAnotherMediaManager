"""Variants: images that look alike on purpose and are no duplicates of each other.

Two catalog images are variants when both lie below the same variant folder of the
catalog (``catalog_info.variant_dirs``; nested entries count as the outer one) or both
belong to the same variant group (``catalog_variants``). The duplicate scan drops their
pairs before it forms groups (:func:`drop_variants`), so each of them is still found
together with a real copy elsewhere (spec: ``specs/varianten.md``).
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import delete, func, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.duplicate_finder.models import VARIANT_GROUP_SEQ, CatalogVariant
from yamm.apps.duplicate_finder.service import Match, ScanResult
from yamm.apps.thumbnail_viewer.models import CatalogImage
from yamm.shared.catalogs import CatalogInfo

#: ids or paths per ``IN`` (asyncpg allows 32767 parameters)
_CHUNK = 5000


class VariantError(ValueError):
    """Images cannot become variants (the message says why)."""


@dataclass(frozen=True, slots=True)
class VariantRules:
    """What makes two files variants: shared variant folders and variant groups."""

    #: absolute folders, sorted (an outer folder comes before the ones inside it)
    dirs: tuple[str, ...] = ()
    #: the variant group of each file that has one
    groups: dict[Path, int] = field(default_factory=dict)

    def folder_of(self, path: Path) -> str | None:
        """Return the outermost variant folder ``path`` lies in (``None``: none)."""
        text_path = str(path)
        return next((d for d in self.dirs if text_path.startswith(f"{d}/")), None)

    def are_variants(self, a: Path, b: Path) -> bool:
        """Whether ``a`` and ``b`` share a variant folder or a variant group."""
        folder = self.folder_of(a)
        if folder is not None and folder == self.folder_of(b):
            return True
        group = self.groups.get(a)
        return group is not None and group == self.groups.get(b)

    def __bool__(self) -> bool:
        """Whether there is any rule at all."""
        return bool(self.dirs or self.groups)


def drop_variants(result: ScanResult, rules: VariantRules) -> tuple[ScanResult, int]:
    """Drop the matches between variants; return the rest and the pairs dropped.

    A file left without matches leaves the result.
    """
    if not rules:
        return result, 0
    kept: ScanResult = {}
    dropped: set[frozenset[Path]] = set()
    for path, matches in result.items():
        rest: list[Match] = []
        for match in matches:
            if rules.are_variants(path, match.file_path):
                dropped.add(frozenset((path, match.file_path)))
            else:
                rest.append(match)
        if rest:
            kept[path] = rest
    return kept, len(dropped)


async def variant_rules(session: AsyncSession, paths: Iterable[Path]) -> VariantRules:
    """Read the catalog's variant folders and the variant groups of ``paths``."""
    migrated = await session.scalar(text("SELECT to_regclass('catalog_variants')"))
    if migrated is None:  # catalog without the migration: no variants yet
        return VariantRules()
    dirs = tuple(sorted(await session.scalar(select(CatalogInfo.variant_dirs)) or ()))
    keys = sorted({str(p) for p in paths})
    groups: dict[Path, int] = {}
    for start in range(0, len(keys), _CHUNK):
        rows = await session.execute(
            select(CatalogImage.path, func.min(CatalogVariant.group_id))
            .join(CatalogVariant, CatalogVariant.image_id == CatalogImage.id)
            .where(CatalogImage.path.in_(keys[start : start + _CHUNK]))
            .group_by(CatalogImage.path)
        )
        groups |= {Path(path): group for path, group in rows}
    return VariantRules(dirs, groups)


@dataclass(frozen=True, slots=True)
class VariantGroup:
    """A variant group after a change: its number and how many images it holds."""

    group_id: int
    images: int


def _chunks(ids: Sequence[int]) -> Iterable[list[int]]:
    for start in range(0, len(ids), _CHUNK):
        yield list(ids[start : start + _CHUNK])


async def mark_variants(session: AsyncSession, image_ids: Iterable[int]) -> VariantGroup:
    """Make the catalog images ``image_ids`` one variant group (the caller commits).

    Groups some of them belong to already are merged into it. Raises
    :class:`VariantError` unless at least two of the images are in the catalog.
    """
    ids: list[int] = []
    for chunk in _chunks(sorted(set(image_ids))):
        ids += await session.scalars(select(CatalogImage.id).where(CatalogImage.id.in_(chunk)))
    if len(ids) < 2:
        raise VariantError("at least two catalog images are needed for a variant group")
    groups: set[int] = set()
    for chunk in _chunks(ids):
        groups.update(
            await session.scalars(
                select(CatalogVariant.group_id).where(CatalogVariant.image_id.in_(chunk)).distinct()
            )
        )
    group_id = min(groups) if groups else int(await session.scalar(VARIANT_GROUP_SEQ.next_value()))
    if others := sorted(groups - {group_id}):
        await session.execute(
            update(CatalogVariant)
            .where(CatalogVariant.group_id.in_(others))
            .values(group_id=group_id)
            .execution_options(synchronize_session=False)
        )
    for chunk in _chunks(ids):
        stmt = insert(CatalogVariant).values([{"image_id": i, "group_id": group_id} for i in chunk])
        await session.execute(
            stmt.on_conflict_do_update(
                index_elements=[CatalogVariant.image_id], set_={"group_id": group_id}
            )
        )
    members = await session.scalar(
        select(func.count()).select_from(CatalogVariant).where(CatalogVariant.group_id == group_id)
    )
    return VariantGroup(group_id, members or 0)


async def unmark_variants(session: AsyncSession, image_ids: Iterable[int]) -> int:
    """Take the images out of their variant groups; return how many were in one."""
    removed = 0
    for chunk in _chunks(sorted(set(image_ids))):
        result = await session.execute(
            delete(CatalogVariant)
            .where(CatalogVariant.image_id.in_(chunk))
            .returning(CatalogVariant.image_id)
        )
        removed += len(result.all())
    return removed


async def variant_groups_of_images(
    session: AsyncSession, image_ids: Iterable[int]
) -> dict[int, VariantGroup]:
    """Return the variant group of each of ``image_ids`` that belongs to one.

    A catalog without the migration has no groups (empty result).
    """
    ids = sorted(set(image_ids))
    if not ids or await session.scalar(text("SELECT to_regclass('catalog_variants')")) is None:
        return {}
    group_of: dict[int, int] = {}
    for chunk in _chunks(ids):
        rows = await session.execute(
            select(CatalogVariant.image_id, CatalogVariant.group_id).where(
                CatalogVariant.image_id.in_(chunk)
            )
        )
        group_of |= {image_id: group_id for image_id, group_id in rows}
    if not group_of:
        return {}
    sizes: dict[int, int] = {}
    for chunk in _chunks(sorted(set(group_of.values()))):
        rows = await session.execute(
            select(CatalogVariant.group_id, func.count())
            .where(CatalogVariant.group_id.in_(chunk))
            .group_by(CatalogVariant.group_id)
        )
        sizes |= {group_id: count for group_id, count in rows}
    return {i: VariantGroup(g, sizes.get(g, 1)) for i, g in group_of.items()}
