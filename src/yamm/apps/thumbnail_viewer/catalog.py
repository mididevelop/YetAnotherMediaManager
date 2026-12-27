"""Read-only query layer over the catalog: multi-tag filtering, tag tree, image tags.

Multi-tag search runs as one grouped query over ``catalog_image_tags`` joined with the
tag closure: with ``match_all`` an image must hit *every* requested tag (``Beach`` AND
``Caribbean``); with ``include_children`` a tag also matches all of its sub-tags.
``exclude_tags`` leaves out every image carrying any of them (sub-tags likewise).
With ``stack_series`` a series shows as one image: its cover, or the first matching
member when the cover does not match.
"""

import asyncio
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import Any, Final

from sqlalchemy import (
    ColumnElement,
    SQLColumnExpression,
    collate,
    distinct,
    func,
    or_,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.duplicate_finder.models import CatalogVariant
from yamm.apps.prompt_manager.models import Prompt, PromptImage, PromptSuggestion
from yamm.apps.prompt_manager.queries import matches_text
from yamm.apps.semantic_search.models import ImageClusterMember
from yamm.apps.thumbnail_viewer.models import (
    DAMAGE_TRUNCATED,
    DAMAGE_UNREADABLE,
    MEDIA_VIDEO,
    SOURCE_NAME,
    SOURCE_USER,
    TEXT_FIELDS,
    CatalogCollectionImage,
    CatalogImage,
    CatalogImageTag,
    CatalogRename,
    CatalogSeries,
    CatalogTag,
    CatalogTagClosure,
)
from yamm.apps.thumbnail_viewer.sizes import unsized
from yamm.shared.catalogs import CatalogInfo
from yamm.shared.database import AnySelect, affected_rows
from yamm.shared.files import RAW_SUFFIXES
from yamm.shared.thumbnails import TRUNCATED_MESSAGE
from yamm.shared.video import PlaybackPlan

#: ``media_type`` of the filter for camera RAW files (they are images with a RAW suffix)
MEDIA_RAW: Final = "raw"
#: ``media_type`` of the filter for videos a browser cannot play as they are
MEDIA_CONVERT: Final = "convert"
_CONVERT_PLANS: Final = (PlaybackPlan.REMUX.value, PlaybackPlan.TRANSCODE.value)
#: a file name of a camera RAW file (case is ignored by the query)
_RAW_NAME: Final = r"\.(" + "|".join(sorted(s.lstrip(".") for s in RAW_SUFFIXES)) + r")$"


class SortOrder(StrEnum):
    """Supported result orders."""

    TAKEN = "taken"
    TAKEN_DESC = "taken_desc"
    RATING = "rating"
    NAME = "name"
    #: largest files first
    SIZE = "size"
    #: the order of an album (only with :attr:`ImageFilter.collection_id`)
    ALBUM = "album"


class RatingOp(StrEnum):
    """How ``min_rating`` compares, as in Darktable's rating filter."""

    GE = "ge"  # at least (0 = any rating)
    EQ = "eq"  # exactly (0 = unrated only)
    LE = "le"  # at most


class MissingMode(StrEnum):
    """How images whose file is gone are treated."""

    HIDE = "hide"
    SHOW = "show"
    ONLY = "only"


@dataclass(frozen=True, slots=True)
class ImageFilter:
    """Filter criteria; empty fields do not restrict the result."""

    tags: tuple[str, ...] = ()
    match_all: bool = True
    include_children: bool = True
    #: leave out images carrying any of these tags (with sub-tags if ``include_children``)
    exclude_tags: tuple[str, ...] = ()
    #: images of one of these artists (``artist|<name>``, sub-tags always included), ANDed
    #: with the rest; unknown ones are skipped, if none is known nothing matches
    artists: tuple[str, ...] = ()
    #: images of one of these works or characters (sub-tags always included), ANDed with
    #: the artists and the rest; unknown ones are skipped, if none is known nothing matches
    works: tuple[str, ...] = ()
    #: only images without any tag (together with ``tags`` nothing matches)
    untagged_only: bool = False
    #: star value compared with ``rating_op``
    min_rating: int = 0
    rating_op: RatingOp = RatingOp.GE
    include_rejected: bool = False
    #: only rejected images (overrides ``include_rejected``)
    only_rejected: bool = False
    color_labels: tuple[int, ...] = ()
    #: images must carry *all* ``color_labels`` instead of any of them
    colors_match_all: bool = False
    #: part of the file name or of a descriptive field (case-insensitive)
    filename: str | None = None
    #: exact camera model / lens
    camera: str | None = None
    lens: str | None = None
    #: shot ranges, both bounds inclusive (``None``: open); images without the value drop
    #: out as soon as one bound is set
    focal_from: float | None = None
    focal_to: float | None = None
    aperture_from: float | None = None
    aperture_to: float | None = None
    iso_from: int | None = None
    iso_to: int | None = None
    #: exposure time in seconds
    exposure_from: float | None = None
    exposure_to: float | None = None
    #: size of the file in bytes, both bounds inclusive (not measured yet: drops out)
    size_from: int | None = None
    size_to: int | None = None
    folder: str | None = None
    #: only images in one of these folders (each with its sub-folders if ``recursive``)
    folders: tuple[str, ...] = ()
    recursive: bool = False
    taken_from: datetime | None = None
    taken_to: datetime | None = None
    missing: MissingMode = MissingMode.HIDE
    #: only images whose file is damaged (truncated or unreadable)
    damaged_only: bool = False
    #: only variants: images of a variant group or below a variant folder of the catalog
    variants_only: bool = False
    #: only images (``image``), videos (``video``), PDFs (``pdf``) or camera RAW files (``raw``)
    media_type: str | None = None
    #: file name extension without the dot (``mkv``), case-insensitive
    extension: str | None = None
    #: leave out images whose file cannot be read at all (for jobs that decode the files)
    skip_unreadable: bool = False
    #: full-text search in the image's prompt (web search syntax)
    prompt_text: str | None = None
    #: images whose prompt has exactly this effective text
    prompt_hash: str | None = None
    #: only images with (``True``) or without (``False``) a prompt
    has_prompt: bool | None = None
    #: only images with (``True``) or without (``False``) an alternative (converted) prompt
    has_suggestion: bool | None = None
    #: generator settings of the image's prompt: exact model / sampler, steps and CFG
    #: scale ranges (both bounds inclusive, ``None``: open)
    prompt_model: str | None = None
    prompt_sampler: str | None = None
    steps_from: int | None = None
    steps_to: int | None = None
    cfg_from: float | None = None
    cfg_to: float | None = None
    #: only these files (e.g. a duplicate group shown in the catalog)
    paths: tuple[str, ...] = ()
    #: one image per series (a stack): the cover or the first matching member
    stack_series: bool = False
    #: only the images of this series, in series order (no stacking)
    series_id: int | None = None
    #: only the images of this album (no stacking)
    collection_id: int | None = None
    #: only the images of this variant group
    variant_group_id: int | None = None
    #: only the images of this topic cluster (semantic search)
    cluster_id: int | None = None


@dataclass(frozen=True, slots=True)
class TagNode:
    """A tag with usage counts (``total`` includes images tagged with sub-tags)."""

    id: int
    path: str
    name: str
    depth: int
    parent_id: int | None
    direct: int
    total: int
    user_created: bool
    synonyms: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ImageTags:
    """Tags of one image; ``user`` lists those assigned in YAMM.

    ``names`` lists those of them only a name in the path gave (``specs/namen.md``).
    """

    all: list[str] = field(default_factory=list)
    user: list[str] = field(default_factory=list)
    names: list[str] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class SearchResult:
    """One page of matching images plus the total count (``None``: not counted)."""

    images: list[CatalogImage]
    total: int | None
    #: bytes of all matching files and how many of them were not measured yet
    total_size: int | None = None
    unsized: int | None = None
    tags: dict[int, ImageTags] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class _TagIds:
    """The filter's tags resolved to ids: wanted ones and excluded ones."""

    include: list[int] = field(default_factory=list)
    exclude: list[int] = field(default_factory=list)
    #: the known artists of the filter (any of them)
    artists: list[int] = field(default_factory=list)
    #: the known works and characters of the filter (any of them)
    works: list[int] = field(default_factory=list)


async def _known_tags(session: AsyncSession, paths: Iterable[str]) -> dict[str, int]:
    """Map the known ones of ``paths`` (case-folded) to their tag ids."""
    wanted = {p.casefold() for p in paths}
    rows = await session.execute(
        select(CatalogTag.id, CatalogTag.path).where(func.lower(CatalogTag.path).in_(wanted))
    )
    return {path.casefold(): tid for tid, path in rows}


async def _tag_ids(session: AsyncSession, f: ImageFilter) -> _TagIds | None:
    """Resolve the filter's tag paths (case-insensitive).

    ``None`` if a wanted tag is unknown (nothing can match); an unknown excluded tag
    excludes nothing and is skipped, an unknown artist too (unless all are unknown).
    """
    include: list[int] = []
    if f.tags:
        found = await _known_tags(session, f.tags)
        if set(found) != {p.casefold() for p in f.tags}:
            return None
        include = list(found.values())
    exclude = list((await _known_tags(session, f.exclude_tags)).values()) if f.exclude_tags else []
    groups: list[list[int]] = []
    for paths in (f.artists, f.works):
        known: list[int] = []
        if paths:
            # a renamed or deleted name in a saved filter must not hide the others
            known = list((await _known_tags(session, paths)).values())
            if not known:
                return None
        groups.append(known)
    return _TagIds(include, exclude, *groups)


def in_folder(folder: str, recursive: bool) -> ColumnElement[bool]:
    """Images in ``folder`` (with its sub-folders if ``recursive``)."""
    folder = folder.rstrip("/")
    if not recursive:
        return CatalogImage.folder == folder
    return or_(
        CatalogImage.folder == folder,
        CatalogImage.folder.startswith(f"{folder}/", autoescape=True),
    )


def _is_variant() -> ColumnElement[bool]:
    """Images of a variant group or below one of the catalog's variant folders."""
    dirs = select(func.unnest(CatalogInfo.variant_dirs).label("path")).subquery("variant_dirs")
    in_variant_folder = (
        select(dirs.c.path)
        .where(
            or_(
                CatalogImage.folder == dirs.c.path,
                func.starts_with(CatalogImage.folder, func.concat(dirs.c.path, "/")),
            )
        )
        .correlate(CatalogImage)
        .exists()
    )
    return or_(CatalogImage.id.in_(select(CatalogVariant.image_id)), in_variant_folder)


def _tagged_with(ids: list[int], include_children: bool) -> AnySelect:
    """Select the ids of images carrying one of the tags ``ids`` (or a sub-tag of them)."""
    matched = (
        select(CatalogImageTag.image_id)
        .join(CatalogTagClosure, CatalogTagClosure.descendant_id == CatalogImageTag.tag_id)
        .where(CatalogTagClosure.ancestor_id.in_(ids))
    )
    if not include_children:
        matched = matched.where(CatalogTagClosure.depth == 0)
    return matched


def _apply_filters(stmt: AnySelect, f: ImageFilter, tag_ids: _TagIds) -> AnySelect:
    """Add all non-tag criteria plus the tag sub-queries to ``stmt``."""
    # AND: one semi-join per tag (a GROUP BY ... HAVING count would hide the number of
    # matches from the planner); OR: one for all of them
    wanted = tag_ids.include
    groups = [[t] for t in wanted] if f.match_all else [wanted] if wanted else []
    for ids in groups:
        stmt = stmt.where(CatalogImage.id.in_(_tagged_with(ids, f.include_children)))
    # any of the artists, any of the works and characters, sub-tags always included
    # (specs/artist-filter.md, specs/serien-figuren.md); the two groups ANDed
    for names in (tag_ids.artists, tag_ids.works):
        if names:
            stmt = stmt.where(CatalogImage.id.in_(_tagged_with(names, True)))
    if tag_ids.exclude:
        # correlated NOT EXISTS: PostgreSQL plans it as an anti-join (NOT IN it cannot)
        hit = _tagged_with(tag_ids.exclude, f.include_children).where(
            CatalogImageTag.image_id == CatalogImage.id
        )
        stmt = stmt.where(~hit.exists())
    if f.untagged_only:
        tagged = select(CatalogImageTag.image_id).where(CatalogImageTag.image_id == CatalogImage.id)
        stmt = stmt.where(~tagged.exists())
    if f.rating_op is RatingOp.EQ:
        stmt = stmt.where(CatalogImage.rating == f.min_rating)
    elif f.rating_op is RatingOp.LE:
        stmt = stmt.where(CatalogImage.rating <= f.min_rating)
    elif f.min_rating:
        stmt = stmt.where(CatalogImage.rating >= f.min_rating)
    if f.missing is MissingMode.HIDE:
        stmt = stmt.where(CatalogImage.missing.is_(False))
    elif f.missing is MissingMode.ONLY:
        stmt = stmt.where(CatalogImage.missing.is_(True))
    if f.damaged_only:
        stmt = stmt.where(CatalogImage.file_damage.is_not(None))
    if f.variants_only:
        stmt = stmt.where(_is_variant())
    if f.media_type == MEDIA_RAW:
        stmt = stmt.where(CatalogImage.filename.regexp_match(_RAW_NAME, flags="i"))
    elif f.media_type == MEDIA_CONVERT:
        stmt = stmt.where(
            CatalogImage.media_type == MEDIA_VIDEO,
            CatalogImage.video_playback.in_(_CONVERT_PLANS),
        )
    elif f.media_type:
        stmt = stmt.where(CatalogImage.media_type == f.media_type)
    if f.extension:
        suffix = "." + f.extension.lower().lstrip(".")
        stmt = stmt.where(func.lower(CatalogImage.filename).like(f"%{suffix}"))
    if f.skip_unreadable:
        stmt = stmt.where(CatalogImage.file_damage.is_distinct_from(DAMAGE_UNREADABLE))
    if f.only_rejected:
        stmt = stmt.where(CatalogImage.rejected.is_(True))
    elif not f.include_rejected:
        stmt = stmt.where(CatalogImage.rejected.is_(False))
    if f.color_labels:
        labels = list(f.color_labels)
        stmt = stmt.where(
            CatalogImage.color_labels.contains(labels)
            if f.colors_match_all
            else CatalogImage.color_labels.overlap(labels)
        )
    if f.filename and f.filename.strip():
        text = f.filename.strip()
        # a name the file had before it was renamed (specs/umbenennen.md) counts too
        renamed = (
            select(CatalogRename.id)
            .where(
                CatalogRename.image_id == CatalogImage.id,
                func.split_part(CatalogRename.old_path, "/", -1).icontains(text, autoescape=True),
            )
            .exists()
        )
        stmt = stmt.where(
            or_(
                *(
                    getattr(CatalogImage, column).icontains(text, autoescape=True)
                    for column in ("filename", *TEXT_FIELDS)
                ),
                renamed,
            )
        )
    if f.camera:
        stmt = stmt.where(CatalogImage.camera_model == f.camera)
    if f.lens:
        stmt = stmt.where(CatalogImage.lens == f.lens)
    for column, low, high in (
        (CatalogImage.focal_length, f.focal_from, f.focal_to),
        (CatalogImage.aperture, f.aperture_from, f.aperture_to),
        (CatalogImage.iso, f.iso_from, f.iso_to),
        (CatalogImage.exposure_time, f.exposure_from, f.exposure_to),
        (CatalogImage.file_size, f.size_from, f.size_to),
    ):
        # a NULL value fails the comparison: images without it drop out
        if low is not None:
            stmt = stmt.where(column >= low)
        if high is not None:
            stmt = stmt.where(column <= high)
    if f.folder:
        stmt = stmt.where(in_folder(f.folder, f.recursive))
    if f.folders:
        stmt = stmt.where(or_(*(in_folder(folder, f.recursive) for folder in f.folders)))
    if f.taken_from:
        stmt = stmt.where(CatalogImage.taken_at >= f.taken_from)
    if f.taken_to:
        stmt = stmt.where(CatalogImage.taken_at < f.taken_to)
    if f.paths:
        stmt = stmt.where(CatalogImage.path.in_(list(f.paths)))
    if f.series_id is not None:
        stmt = stmt.where(CatalogImage.series_id == f.series_id)
    if f.collection_id is not None:
        stmt = stmt.where(
            CatalogImage.id.in_(
                select(CatalogCollectionImage.image_id).where(
                    CatalogCollectionImage.collection_id == f.collection_id
                )
            )
        )
    if f.variant_group_id is not None:
        stmt = stmt.where(
            CatalogImage.id.in_(
                select(CatalogVariant.image_id).where(CatalogVariant.group_id == f.variant_group_id)
            )
        )
    if f.cluster_id is not None:
        stmt = stmt.where(
            CatalogImage.id.in_(
                select(ImageClusterMember.image_id).where(
                    ImageClusterMember.cluster_id == f.cluster_id
                )
            )
        )
    return _apply_prompt_filters(stmt, f)


def _series_covers(f: ImageFilter, tag_ids: _TagIds) -> AnySelect:
    """Select the id of the first image matching ``f`` per series (cover first).

    Only images of a series are sorted: images without one need no representative.
    """
    is_cover = func.coalesce(CatalogImage.id == CatalogSeries.cover_id, False)
    return _apply_filters(
        select(CatalogImage.id)
        .outerjoin(CatalogSeries, CatalogSeries.id == CatalogImage.series_id)
        .where(CatalogImage.series_id.is_not(None))
        .ext(distinct_on(CatalogImage.series_id))
        .order_by(
            CatalogImage.series_id, is_cover.desc(), CatalogImage.series_pos, CatalogImage.id
        ),
        f,
        tag_ids,
    )


def _restrict(stmt: AnySelect, f: ImageFilter, tag_ids: _TagIds) -> AnySelect:
    """Restrict ``stmt`` (over ``catalog_images``) to the images ``f`` shows.

    Stacked, a series shows only its first matching image (:func:`_series_covers`). The
    covers are joined rather than tested with ``IN``: inside an ``OR`` the planner then
    scans every image instead of the few a tag selects.
    """
    stmt = _apply_filters(stmt, f, tag_ids)
    if f.stack_series and f.series_id is None and f.collection_id is None:
        covers = _series_covers(f, tag_ids).subquery("covers")
        stmt = stmt.outerjoin(covers, covers.c.id == CatalogImage.id).where(
            or_(CatalogImage.series_id.is_(None), covers.c.id.is_not(None))
        )
    return stmt


def _apply_prompt_filters(stmt: AnySelect, f: ImageFilter) -> AnySelect:
    """Restrict ``stmt`` to images whose prompt matches ``f``."""
    text = f.prompt_text.strip() if f.prompt_text else ""
    generator: list[ColumnElement[bool]] = []
    if f.prompt_model:
        generator.append(Prompt.model == f.prompt_model)
    if f.prompt_sampler:
        generator.append(Prompt.sampler == f.prompt_sampler)
    if f.steps_from is not None:
        generator.append(Prompt.steps >= f.steps_from)
    if f.steps_to is not None:
        generator.append(Prompt.steps <= f.steps_to)
    if f.cfg_from is not None:
        generator.append(Prompt.cfg_scale >= f.cfg_from)
    if f.cfg_to is not None:
        generator.append(Prompt.cfg_scale <= f.cfg_to)
    if text or f.prompt_hash or f.has_prompt or generator:
        with_prompt = select(PromptImage.image_id).join(Prompt, Prompt.id == PromptImage.prompt_id)
        if text:
            with_prompt = with_prompt.where(matches_text(text))
        if f.prompt_hash:
            with_prompt = with_prompt.where(Prompt.effective_hash == f.prompt_hash)
        if generator:
            with_prompt = with_prompt.where(*generator)
        stmt = stmt.where(CatalogImage.id.in_(with_prompt))
    elif f.has_prompt is False:
        stmt = stmt.where(CatalogImage.id.not_in(select(PromptImage.image_id)))
    if f.has_suggestion is not None:
        converted = select(PromptSuggestion.image_id)
        stmt = stmt.where(
            CatalogImage.id.in_(converted)
            if f.has_suggestion
            else CatalogImage.id.not_in(converted)
        )
    return stmt


#: file name compared with digit runs as numbers (p2 before p10, p0 before p01 before p10)
_NATURAL_NAME = collate(CatalogImage.filename, "yamm_natural")

_ORDER: dict[SortOrder, tuple[SQLColumnExpression[Any], ...]] = {
    SortOrder.TAKEN: (CatalogImage.taken_at.asc().nulls_last(), CatalogImage.id),
    SortOrder.TAKEN_DESC: (CatalogImage.taken_at.desc().nulls_last(), CatalogImage.id),
    SortOrder.RATING: (CatalogImage.rating.desc(), CatalogImage.taken_at.desc(), CatalogImage.id),
    SortOrder.SIZE: (CatalogImage.file_size.desc().nulls_last(), CatalogImage.id),
    SortOrder.NAME: (CatalogImage.folder, _NATURAL_NAME, CatalogImage.id),
}
#: the images of one series are always shown in series order
_SERIES_ORDER: tuple[SQLColumnExpression[Any], ...] = (
    CatalogImage.series_pos.asc().nulls_last(),
    CatalogImage.id,
)


def _ordering(f: ImageFilter, order: SortOrder) -> tuple[SQLColumnExpression[Any], ...]:
    """Return the order of the images shown for ``f``.

    A series is shown in series order unless by name; the order of an album needs an album
    (raises :class:`ValueError` without).
    """
    if order is SortOrder.ALBUM:
        if f.collection_id is None:
            raise ValueError("order 'album' needs an album")
        place = (
            select(CatalogCollectionImage.pos)
            .where(
                CatalogCollectionImage.collection_id == f.collection_id,
                CatalogCollectionImage.image_id == CatalogImage.id,
            )
            .scalar_subquery()
        )
        return (place.asc(), CatalogImage.id.asc())
    if f.series_id is not None and order is not SortOrder.NAME:
        return _SERIES_ORDER
    return _ORDER[order]


async def search_images(
    session: AsyncSession,
    f: ImageFilter,
    *,
    order: SortOrder = SortOrder.TAKEN_DESC,
    limit: int = 200,
    offset: int = 0,
    with_tags: bool = True,
    with_total: bool = True,
) -> SearchResult:
    """Return one page of images matching ``f`` and the total number of matches.

    Without ``with_total`` the matches are not counted (e.g. for the next page).
    """
    tag_ids = await _tag_ids(session, f)
    if tag_ids is None:
        return SearchResult(images=[], total=0, total_size=0, unsized=0)

    total = total_size = not_measured = None
    if with_total:
        base = _restrict(
            select(CatalogImage.file_size, unsized().label("unsized")), f, tag_ids
        ).subquery()
        counted = await session.execute(
            select(
                func.count(),
                func.coalesce(func.sum(base.c.file_size), 0),
                func.count().filter(base.c.unsized),
            ).select_from(base)
        )
        total, total_size, not_measured = (int(n) for n in counted.one())
    page = _restrict(select(CatalogImage), f, tag_ids)
    images = list(
        (
            await session.scalars(page.order_by(*_ordering(f, order)).limit(limit).offset(offset))
        ).all()
    )
    tags = await tags_of_images(session, [i.id for i in images]) if with_tags else {}
    return SearchResult(
        images=images, total=total, tags=tags, total_size=total_size, unsized=not_measured
    )


async def matching_images(
    session: AsyncSession, f: ImageFilter | None = None, image_ids: Sequence[int] = ()
) -> list[CatalogImage]:
    """Return *all* images matching ``f`` (or with ``image_ids``), by folder and name."""
    stmt = select(CatalogImage)
    if image_ids:
        stmt = stmt.where(CatalogImage.id.in_(list(image_ids)))
    elif f is not None:
        tag_ids = await _tag_ids(session, f)
        if tag_ids is None:
            return []
        stmt = _restrict(stmt, f, tag_ids)
    order = (CatalogImage.folder, _NATURAL_NAME, CatalogImage.version)
    return list((await session.scalars(stmt.order_by(*order))).all())


async def matching_image_ids(
    session: AsyncSession, f: ImageFilter, *, limit: int, order: SortOrder | None = None
) -> list[int]:
    """Return the ids of *all* images matching ``f`` (at most ``limit``).

    With ``order`` they come in the order ``search_images`` shows them (e.g. for a
    slideshow), else by id.
    """
    tag_ids = await _tag_ids(session, f)
    if tag_ids is None:
        return []
    stmt = _restrict(select(CatalogImage.id), f, tag_ids)
    ordering = (CatalogImage.id,) if order is None else _ordering(f, order)
    return list((await session.scalars(stmt.order_by(*ordering).limit(limit))).all())


async def image_id_query(session: AsyncSession, f: ImageFilter) -> AnySelect | None:
    """Return a query of the ids of all images matching ``f`` (``None``: unknown tag)."""
    tag_ids = await _tag_ids(session, f)
    if tag_ids is None:
        return None
    return _restrict(select(CatalogImage.id), f, tag_ids)


async def image_paths(session: AsyncSession, f: ImageFilter) -> list[Path]:
    """Return the files of *all* images matching ``f`` (no paging), sorted by path."""
    tag_ids = await _tag_ids(session, f)
    if tag_ids is None:
        return []
    stmt = _restrict(select(CatalogImage.path).distinct(), f, tag_ids)
    return [Path(p) for p in (await session.scalars(stmt.order_by(CatalogImage.path))).all()]


async def mark_missing(
    session: AsyncSession, paths: Iterable[Path | str], missing: bool = True
) -> int:
    """Set the ``missing`` flag of the catalog images stored at ``paths``."""
    wanted = sorted({str(p) for p in paths})
    if not wanted:
        return 0
    result = await session.execute(
        update(CatalogImage)
        .where(CatalogImage.path.in_(wanted), CatalogImage.missing.is_not(missing))
        .values(missing=missing)
    )
    return affected_rows(result)


@dataclass(frozen=True, slots=True)
class FileDamage:
    """What decoding a file found: ``damage`` is a ``DAMAGE_*`` value, ``None`` if fine."""

    damage: str | None
    error: str | None = None

    @classmethod
    def decoded(cls, truncated: bool) -> FileDamage:
        """Return the state of a decoded file (``truncated``: needed the tolerant mode)."""
        return cls(DAMAGE_TRUNCATED, TRUNCATED_MESSAGE) if truncated else cls(None)


async def mark_damage(session: AsyncSession, states: Mapping[str, FileDamage]) -> int:
    """Store the damage found for the files at these paths; return the changed rows."""
    changed = 0
    fine = sorted(path for path, state in states.items() if state.damage is None)
    if fine:
        result = await session.execute(
            update(CatalogImage)
            .where(CatalogImage.path.in_(fine), CatalogImage.file_damage.is_not(None))
            .values(file_damage=None, file_error=None)
        )
        changed += affected_rows(result)
    for path, state in sorted(states.items()):
        if state.damage is None:
            continue
        result = await session.execute(
            update(CatalogImage)
            .where(
                CatalogImage.path == path,
                or_(
                    CatalogImage.file_damage.is_distinct_from(state.damage),
                    CatalogImage.file_error.is_distinct_from(state.error),
                ),
            )
            .values(file_damage=state.damage, file_error=state.error)
        )
        changed += affected_rows(result)
    return changed


async def tags_of_images(session: AsyncSession, image_ids: Sequence[int]) -> dict[int, ImageTags]:
    """Return the directly assigned tag paths of each image, marking YAMM assignments."""
    if not image_ids:
        return {}
    sources = func.array_agg(CatalogImageTag.source)
    rows = await session.execute(
        select(CatalogImageTag.image_id, CatalogTag.path, sources)
        .join(CatalogTag, CatalogTag.id == CatalogImageTag.tag_id)
        .where(CatalogImageTag.image_id.in_(image_ids))
        .group_by(CatalogImageTag.image_id, CatalogTag.path)
        .order_by(CatalogTag.path)
    )
    result: dict[int, ImageTags] = defaultdict(ImageTags)
    for image_id, path, given_by in rows:
        tags = result[image_id]
        tags.all.append(path)
        if SOURCE_USER in given_by or SOURCE_NAME in given_by:
            tags.user.append(path)
        if set(given_by) == {SOURCE_NAME}:
            tags.names.append(path)
    return dict(result)


async def unused_tags(session: AsyncSession) -> list[str]:
    """Return the paths of the tags that no image has, neither directly nor by a sub-tag."""
    direct = select(CatalogImageTag.tag_id).where(CatalogImageTag.tag_id == CatalogTag.id).exists()
    below = (
        select(CatalogImageTag.tag_id)
        .join(CatalogTagClosure, CatalogTagClosure.descendant_id == CatalogImageTag.tag_id)
        .where(CatalogTagClosure.ancestor_id == CatalogTag.id)
        .exists()
    )
    paths = await session.scalars(
        select(CatalogTag.path).where(~direct, ~below).order_by(CatalogTag.path)
    )
    return list(paths)


async def tag_tree(session: AsyncSession) -> list[TagNode]:
    """Return all tags ordered by path with direct and hierarchical image counts."""
    direct = (
        select(func.count(distinct(CatalogImageTag.image_id)))
        .where(CatalogImageTag.tag_id == CatalogTag.id)
        .scalar_subquery()
    )
    total = (
        select(func.count(distinct(CatalogImageTag.image_id)))
        .join(CatalogTagClosure, CatalogTagClosure.descendant_id == CatalogImageTag.tag_id)
        .where(CatalogTagClosure.ancestor_id == CatalogTag.id)
        .scalar_subquery()
    )
    rows = await session.execute(
        select(
            CatalogTag.id,
            CatalogTag.path,
            CatalogTag.name,
            CatalogTag.depth,
            CatalogTag.parent_id,
            direct,
            total,
            CatalogTag.user_created,
            CatalogTag.synonyms,
        ).order_by(func.lower(CatalogTag.path))
    )
    return [TagNode(*row[:-1], synonyms=tuple(row[-1] or ())) for row in rows]


@dataclass(frozen=True, slots=True)
class FolderCount:
    """A Darktable folder and its number of catalog images."""

    folder: str
    images: int


@dataclass(frozen=True, slots=True)
class CatalogStats:
    """Size and freshness of the catalog."""

    images: int
    tags: int
    last_synced: datetime | None
    missing: int = 0
    #: present images whose file is truncated or unreadable
    damaged: int = 0


async def folder_counts(session: AsyncSession) -> list[FolderCount]:
    """Return all folders with their counts of present images, sorted by path."""
    rows = await session.execute(
        select(CatalogImage.folder, func.count())
        .where(CatalogImage.missing.is_(False))
        .group_by(CatalogImage.folder)
        .order_by(CatalogImage.folder)
    )
    return [FolderCount(folder, count) for folder, count in rows]


@dataclass(frozen=True, slots=True)
class UnreachableFolder:
    """A folder that does not exist although catalog images lie below it."""

    #: the topmost missing folder (its parent exists): what has to be mounted or connected
    path: str
    images: int


def _unreachable(counts: list[tuple[str, int]]) -> list[UnreachableFolder]:
    """Group missing catalog folders by their topmost missing ancestor (blocking)."""
    exists: dict[Path, bool] = {}

    def is_dir(path: Path) -> bool:
        if path not in exists:
            exists[path] = path.is_dir()
        return exists[path]

    found: dict[Path, int] = {}
    for folder, images in counts:
        path = Path(folder)
        if not path.is_absolute() or is_dir(path):
            continue
        top = path
        for parent in path.parents:
            if is_dir(parent):
                break
            top = parent
        found[top] = found.get(top, 0) + images
    return [UnreachableFolder(str(p), n) for p, n in sorted(found.items())]


async def unreachable_folders(session: AsyncSession) -> list[UnreachableFolder]:
    """Return folders of catalog images that cannot be reached at all.

    E.g. a drive that is not connected, or a folder not mounted into the container: all
    images below it count as missing, but the files are probably fine.
    """
    rows = await session.execute(
        select(CatalogImage.folder, func.count()).group_by(CatalogImage.folder)
    )
    counts = [(folder, count) for folder, count in rows]
    return await asyncio.to_thread(_unreachable, counts)


async def catalog_stats(session: AsyncSession) -> CatalogStats:
    """Return counts and the time of the last sync."""
    images, last, missing, damaged = (
        await session.execute(
            select(
                func.count(),
                func.max(CatalogImage.synced_at),
                func.count().filter(CatalogImage.missing),
                func.count().filter(
                    CatalogImage.file_damage.is_not(None), CatalogImage.missing.is_(False)
                ),
            )
        )
    ).one()
    tags = await session.scalar(select(func.count()).select_from(CatalogTag)) or 0
    return CatalogStats(
        images=images, tags=tags, last_synced=last, missing=missing, damaged=damaged
    )


async def get_image(session: AsyncSession, image_id: int) -> CatalogImage | None:
    """Return one catalog image by id."""
    return await session.get(CatalogImage, image_id)


@dataclass(frozen=True, slots=True)
class CameraCount:
    """A camera model or lens and the number of (present) images taken with it."""

    name: str
    images: int
    maker: str | None = None


@dataclass(frozen=True, slots=True)
class ShotRange:
    """Smallest and largest value of a shot setting among the (present) images."""

    min: float
    max: float


#: the shot settings with a range filter, by the name the API uses
SHOT_COLUMNS: Final = {
    "focal": CatalogImage.focal_length,
    "aperture": CatalogImage.aperture,
    "iso": CatalogImage.iso,
    "exposure": CatalogImage.exposure_time,
}


async def shot_ranges(session: AsyncSession) -> dict[str, ShotRange | None]:
    """Return the range of each shot setting (``None``: no image has a value)."""
    row = (
        await session.execute(
            select(
                *(
                    part
                    for column in SHOT_COLUMNS.values()
                    for part in (func.min(column), func.max(column))
                )
            ).where(CatalogImage.missing.is_(False))
        )
    ).one()
    ranges: dict[str, ShotRange | None] = {}
    for index, name in enumerate(SHOT_COLUMNS):
        low, high = row[2 * index], row[2 * index + 1]
        ranges[name] = None if low is None else ShotRange(float(low), float(high))
    return ranges


async def camera_counts(session: AsyncSession) -> tuple[list[CameraCount], list[CameraCount]]:
    """Return the cameras and the lenses of the catalog, most used first."""
    cameras = await session.execute(
        select(CatalogImage.camera_model, func.count(), func.max(CatalogImage.camera_maker))
        .where(CatalogImage.camera_model.is_not(None), CatalogImage.missing.is_(False))
        .group_by(CatalogImage.camera_model)
        .order_by(func.count().desc(), CatalogImage.camera_model)
    )
    lenses = await session.execute(
        select(CatalogImage.lens, func.count())
        .where(CatalogImage.lens.is_not(None), CatalogImage.missing.is_(False))
        .group_by(CatalogImage.lens)
        .order_by(func.count().desc(), CatalogImage.lens)
    )
    return (
        [CameraCount(name, count, maker) for name, count, maker in cameras if name],
        [CameraCount(name, count) for name, count in lenses if name],
    )
