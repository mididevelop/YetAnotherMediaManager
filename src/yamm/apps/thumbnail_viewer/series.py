"""Series of nearly equal images: burst shots of a camera and batches of AI images.

A series is a ``catalog_series`` row; its images point to it (``series_id``) and keep
their place (``series_pos``). The grid shows a series as one stack with its cover
image, the duplicate scan compares only that image (see ``ImageFilter.stack_series``).

Series are made by hand from a selection, taken over from Darktable groups, or found by
:func:`detect_series`, which only proposes them:

* images with a prompt (AI): one prompt text, model and size generated shortly after
  each other is a *batch* (the seeds differ); one seed and model with changed prompts
  is a *variation*. Ordered by creation time, then seed.
* images with a camera: same camera and folder, seconds apart (a burst); a stored
  embedding (duplicate analysis) may split a burst where the picture changes.
* other images: same folder, close in time *and* in look (embeddings required).
"""

import math
import re
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from sqlalchemy import ColumnElement, Subquery, and_, delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from yamm.apps.duplicate_finder.models import ImageEmbedding
from yamm.apps.prompt_manager.models import Prompt, PromptImage
from yamm.apps.thumbnail_viewer.catalog import ImageFilter, image_id_query, in_folder
from yamm.apps.thumbnail_viewer.models import (
    SERIES_AI_BATCH,
    SERIES_AI_VARIATION,
    SERIES_CAMERA,
    SERIES_KINDS,
    SERIES_MANUAL,
    SERIES_SIMILAR,
    CatalogImage,
    CatalogSeries,
)
from yamm.shared.logging import get_logger

log = get_logger(__name__)

#: most images one detection looks at
MAX_DETECT_IMAGES = 200_000
_CHUNK = 5000


def natural_key(name: str) -> list[tuple[int, int, str]]:
    """Return a sort key of ``name`` that compares digit runs as numbers (p2 < p10)."""
    return [
        (0, int(part), part) if part.isdigit() else (1, 0, part.lower())
        for part in re.split(r"(\d+)", name)
        if part
    ]


class SeriesError(ValueError):
    """A series operation that cannot be done (unknown series, too few images, …)."""


@dataclass(frozen=True, slots=True)
class DetectOptions:
    """Limits of :func:`detect_series`."""

    #: most seconds between two shots of a burst
    camera_gap: float = 2.0
    #: most seconds between two generated images of a batch or variation (also between
    #: images without camera and prompt); ``None``: no time limit
    ai_gap: float | None = 300.0
    #: most cosine distance between neighbours (stored embeddings); ``None``: not checked,
    #: which also leaves out images that have neither a camera nor a prompt
    max_distance: float | None = 0.1
    #: fewest images of a proposed series
    min_images: int = 3


@dataclass(frozen=True, slots=True)
class Candidate:
    """What the detection knows of one image."""

    id: int
    folder: str
    filename: str
    path: str
    taken_at: datetime | None
    rating: int = 0
    rejected: bool = False
    camera: str | None = None
    # of the linked prompt, if any
    has_prompt: bool = False
    model: str | None = None
    prompt_hash: str | None = None
    seed: int | None = None
    #: creation time of the prompt (local, without zone)
    generated_at: datetime | None = None
    width: int | None = None
    height: int | None = None

    @property
    def time(self) -> datetime | None:
        """Creation time of an AI image, otherwise the capture time."""
        return self.generated_at or self.taken_at


@dataclass(slots=True)
class Proposal:
    """A series found by :func:`detect_series` (images in series order)."""

    kind: str
    name: str
    image_ids: list[int]
    cover_id: int


@dataclass(slots=True)
class SeriesInfo:
    """The series of one image."""

    id: int
    name: str
    kind: str
    size: int
    cover_id: int | None
    position: int | None = None


@dataclass(slots=True)
class SeriesSummary:
    """One series of the overview: size, time span and number of folders."""

    id: int
    name: str
    kind: str
    size: int
    cover_id: int | None
    first_taken: datetime | None
    last_taken: datetime | None
    folders: int
    #: peculiarities (:data:`SERIES_ISSUES`) of the series
    issues: list[str] = field(default_factory=list)


@dataclass(slots=True)
class SeriesPage:
    """A page of the series overview and the number of series that match."""

    total: int
    items: list[SeriesSummary]


@dataclass(slots=True)
class Detection:
    """Proposals of one detection run and how many images it looked at."""

    images: int
    proposals: list[Proposal] = field(default_factory=list)


# --- detection (pure) --------------------------------------------------------------------


def _runs[T](items: Sequence[T], time: Callable[[T], datetime], gap: float | None) -> list[list[T]]:
    """Split time-ordered ``items`` where two neighbours are more than ``gap`` s apart.

    Without ``gap`` all ``items`` are one run.
    """
    runs: list[list[T]] = []
    for item in items:
        if runs and (gap is None or (time(item) - time(runs[-1][-1])).total_seconds() <= gap):
            runs[-1].append(item)
        else:
            runs.append([item])
    return runs


def cosine_distance(a: Sequence[float], b: Sequence[float]) -> float:
    """Return the cosine distance of two vectors (0 = same direction)."""
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return 1.0 - dot / norm if norm else 1.0


def _split_by_look(
    run: list[Candidate],
    embeddings: Mapping[str, Sequence[float]],
    max_distance: float,
    *,
    required: bool,
) -> list[list[Candidate]]:
    """Split ``run`` where neighbours look different.

    Without an embedding the neighbours stay together, unless ``required``.
    """
    parts: list[list[Candidate]] = [[run[0]]]
    for before, image in zip(run, run[1:], strict=False):
        a, b = embeddings.get(before.path), embeddings.get(image.path)
        if a is None or b is None:
            apart = required
        else:
            apart = cosine_distance(a, b) > max_distance
        if apart:
            parts.append([image])
        else:
            parts[-1].append(image)
    return parts


def _cover(images: Sequence[Candidate]) -> int:
    """Pick the cover: the best rated image that is not rejected, the first on a tie."""
    return min(enumerate(images), key=lambda e: (e[1].rejected, -e[1].rating, e[0]))[1].id


def _when(moment: datetime | None, pattern: str = "%d.%m.%Y %H:%M:%S") -> str:
    return moment.strftime(pattern) if moment else "ohne Datum"


def _seeds(images: Sequence[Candidate]) -> str:
    seeds = sorted({i.seed for i in images if i.seed is not None})
    if not seeds:
        return ""
    return f" · Seed {seeds[0]}" if len(seeds) == 1 else f" · Seed {seeds[0]}–{seeds[-1]}"


def _name(kind: str, images: Sequence[Candidate]) -> str:
    first = images[0]
    match kind:
        case "camera":
            return f"{first.camera} · {_when(first.taken_at)}"
        case "ai_batch":
            return f"Batch · {_when(first.time, '%d.%m.%Y %H:%M')}{_seeds(images)}"
        case "ai_variation":
            return f"Variation{_seeds(images)} · {_when(first.time, '%d.%m.%Y %H:%M')}"
        case _:
            return f"{Path(first.folder).name or first.folder} · {_when(first.time)}"


def _proposal(kind: str, images: list[Candidate]) -> Proposal:
    return Proposal(kind, _name(kind, images)[:200], [i.id for i in images], _cover(images))


def _grouped[K](
    images: Iterable[Candidate], key: Callable[[Candidate], K]
) -> dict[K, list[Candidate]]:
    groups: dict[K, list[Candidate]] = defaultdict(list)
    for image in images:
        groups[key(image)].append(image)
    return groups


def _ai_order(i: Candidate) -> tuple[datetime, int, str]:
    assert i.time is not None
    return i.time, i.seed if i.seed is not None else 0, i.filename


def propose_ai(images: Sequence[Candidate], options: DetectOptions) -> list[Proposal]:
    """Find batches (one prompt, several seeds), then variations (one seed) among the rest."""
    dated = [i for i in images if i.has_prompt and i.time is not None]
    proposals: list[Proposal] = []
    taken: set[int] = set()
    batches = _grouped(dated, lambda i: (i.folder, i.model, i.prompt_hash, i.width, i.height))
    for group in batches.values():
        for run in _runs(sorted(group, key=_ai_order), lambda i: i.time, options.ai_gap):
            if len(run) >= options.min_images:
                proposals.append(_proposal(SERIES_AI_BATCH, run))
                taken.update(i.id for i in run)
    rest = [i for i in dated if i.id not in taken and i.seed is not None]
    for group in _grouped(rest, lambda i: (i.folder, i.model, i.seed)).values():
        for run in _runs(sorted(group, key=_ai_order), lambda i: i.time, options.ai_gap):
            if len(run) >= options.min_images:
                proposals.append(_proposal(SERIES_AI_VARIATION, run))
    return proposals


def time_runs(images: Sequence[Candidate], options: DetectOptions) -> list[list[Candidate]]:
    """Group the images without prompt by folder (and camera) and split them by time.

    Returns the runs of at least ``min_images`` images; those without camera only when
    the look is checked (``max_distance``).
    """
    plain = [i for i in images if not i.has_prompt and i.taken_at is not None]
    runs: list[list[Candidate]] = []
    for (_, camera), group in _grouped(plain, lambda i: (i.folder, i.camera)).items():
        if camera is None and options.max_distance is None:
            continue
        gap = options.camera_gap if camera else options.ai_gap
        ordered = sorted(group, key=lambda i: (i.taken_at, natural_key(i.filename)))
        runs += [
            run
            for run in _runs(ordered, lambda i: i.taken_at, gap)
            if len(run) >= options.min_images
        ]
    return runs


def propose_by_time(
    runs: Iterable[list[Candidate]],
    embeddings: Mapping[str, Sequence[float]],
    options: DetectOptions,
) -> list[Proposal]:
    """Turn time runs into proposals, split where the look changes (if checked)."""
    proposals: list[Proposal] = []
    for run in runs:
        camera = run[0].camera is not None
        parts = [run]
        if options.max_distance is not None:
            parts = _split_by_look(run, embeddings, options.max_distance, required=not camera)
        kind = SERIES_CAMERA if camera else SERIES_SIMILAR
        proposals += [_proposal(kind, part) for part in parts if len(part) >= options.min_images]
    return proposals


# --- detection (database) ----------------------------------------------------------------


def _local(moment: datetime | None) -> datetime | None:
    """Prompt dates (UTC) as local times without zone, like the catalog's dates."""
    return moment.astimezone().replace(tzinfo=None) if moment else None


async def candidates(session: AsyncSession, f: ImageFilter) -> list[Candidate]:
    """Return the images of ``f`` that are in no series yet, with their prompt data."""
    ids = await image_id_query(session, f)
    if ids is None:
        return []
    rows = await session.execute(
        select(
            CatalogImage.id,
            CatalogImage.folder,
            CatalogImage.filename,
            CatalogImage.path,
            CatalogImage.taken_at,
            CatalogImage.rating,
            CatalogImage.rejected,
            CatalogImage.camera_model,
            Prompt.id,
            Prompt.model,
            Prompt.effective_hash,
            Prompt.seed,
            Prompt.generated_at,
            Prompt.width,
            Prompt.height,
        )
        .outerjoin(PromptImage, PromptImage.image_id == CatalogImage.id)
        .outerjoin(Prompt, Prompt.id == PromptImage.prompt_id)
        .where(CatalogImage.id.in_(ids), CatalogImage.series_id.is_(None))
        .order_by(CatalogImage.id)
        .limit(MAX_DETECT_IMAGES)
    )
    return [
        Candidate(
            id=r[0],
            folder=r[1],
            filename=r[2],
            path=r[3],
            taken_at=r[4],
            rating=r[5],
            rejected=r[6],
            camera=r[7] or None,
            has_prompt=r[8] is not None,
            model=r[9],
            prompt_hash=r[10],
            seed=r[11],
            generated_at=_local(r[12]),
            width=r[13],
            height=r[14],
        )
        for r in rows
    ]


async def _embeddings(session: AsyncSession, paths: Sequence[str]) -> dict[str, list[float]]:
    found: dict[str, list[float]] = {}
    for start in range(0, len(paths), _CHUNK):
        rows = await session.execute(
            select(ImageEmbedding.file_path, ImageEmbedding.embedding).where(
                ImageEmbedding.file_path.in_(paths[start : start + _CHUNK])
            )
        )
        found |= {path: [float(x) for x in vector] for path, vector in rows}
    return found


async def detect_series(
    session: AsyncSession, f: ImageFilter, options: DetectOptions | None = None
) -> Detection:
    """Propose series among the images of ``f`` that are in no series yet (no changes)."""
    options = options or DetectOptions()
    found = await candidates(session, f)
    proposals = propose_ai(found, options)
    runs = time_runs(found, options)
    embeddings: dict[str, list[float]] = {}
    if options.max_distance is not None and runs:
        embeddings = await _embeddings(session, sorted({i.path for run in runs for i in run}))
    proposals += propose_by_time(runs, embeddings, options)
    proposals.sort(key=lambda p: p.image_ids[0])
    return Detection(images=len(found), proposals=proposals)


# --- changes -----------------------------------------------------------------------------


async def prune_series(session: AsyncSession) -> int:
    """Dissolve series with fewer than two images and give every series a cover.

    Returns the number of series dissolved.
    """
    small = (
        select(CatalogImage.series_id)
        .where(CatalogImage.series_id.is_not(None))
        .group_by(CatalogImage.series_id)
        .having(func.count() < 2)
    )
    await session.execute(
        update(CatalogImage)
        .where(CatalogImage.series_id.in_(small))
        .values(series_id=None, series_pos=None)
    )
    members = select(CatalogImage.id).where(CatalogImage.series_id == CatalogSeries.id)
    removed = await session.execute(
        delete(CatalogSeries).where(~members.exists()).returning(CatalogSeries.id)
    )
    first = (
        select(CatalogImage.id)
        .where(CatalogImage.series_id == CatalogSeries.id)
        .order_by(CatalogImage.series_pos.asc().nulls_last(), CatalogImage.id)
        .limit(1)
        .scalar_subquery()
    )
    cover_is_member = (
        select(CatalogImage.id)
        .where(
            CatalogImage.id == CatalogSeries.cover_id, CatalogImage.series_id == CatalogSeries.id
        )
        .exists()
    )
    await session.execute(
        update(CatalogSeries)
        .where(or_(CatalogSeries.cover_id.is_(None), ~cover_is_member))
        .values(cover_id=first)
    )
    return len(removed.all())


async def _set_members(session: AsyncSession, series_id: int | None, ids: Sequence[int]) -> None:
    """Put ``ids`` into series ``series_id`` in this order (``None``: out of their series)."""
    rows = [
        {"id": image_id, "series_id": series_id, "series_pos": None if series_id is None else pos}
        for pos, image_id in enumerate(ids)
    ]
    for start in range(0, len(rows), _CHUNK):
        await session.execute(update(CatalogImage), rows[start : start + _CHUNK])


async def create_series(
    session: AsyncSession,
    image_ids: Sequence[int],
    *,
    kind: str = SERIES_MANUAL,
    name: str | None = None,
    cover_id: int | None = None,
    ordered: bool = False,
    prune: bool = True,
) -> CatalogSeries:
    """Make a series of ``image_ids``; they leave the series they were in.

    Without ``ordered`` the images are ordered by capture time and name. Raises
    :class:`SeriesError` for fewer than two known images. Without ``prune`` the caller
    calls :func:`prune_series` once after several series.
    """
    wanted = list(dict.fromkeys(image_ids))
    rows = (
        await session.execute(
            select(CatalogImage.id, CatalogImage.taken_at, CatalogImage.filename).where(
                CatalogImage.id.in_(wanted)
            )
        )
    ).all()
    if len(rows) < 2:
        raise SeriesError("a series needs at least two catalog images")
    if ordered:
        known = {r.id for r in rows}
        ids = [i for i in wanted if i in known]
    else:
        by_time = sorted(
            rows, key=lambda r: (r.taken_at is None, r.taken_at or 0, natural_key(r.filename))
        )
        ids = [r.id for r in by_time]
    if cover_id not in ids:
        cover_id = ids[0]
    if name is None or not name.strip():
        first = min((r.taken_at for r in rows if r.taken_at), default=None)
        name = f"Serie · {_when(first)}"
    series = CatalogSeries(name=name.strip()[:200], kind=kind, cover_id=cover_id)
    session.add(series)
    await session.flush()
    await _set_members(session, series.id, ids)
    if prune:
        await prune_series(session)
    return series


async def series_from_folder(
    session: AsyncSession, folder: str, *, recursive: bool = False
) -> list[CatalogSeries]:
    """Make a series of the images of ``folder`` (one per sub-folder if ``recursive``).

    The images are ordered by file name, digit runs as numbers (p2 before p10), and the
    series is named after its folder. Folders with fewer than two images make none;
    the images leave the series they were in.
    """
    folder = folder.rstrip("/")
    rows = (
        await session.execute(
            select(CatalogImage.id, CatalogImage.folder, CatalogImage.filename).where(
                in_folder(folder, recursive), CatalogImage.missing.is_(False)
            )
        )
    ).all()
    by_folder: dict[str, list[tuple[str, int]]] = defaultdict(list)
    for row in rows:
        by_folder[row.folder].append((row.filename, row.id))
    made: list[CatalogSeries] = []
    for path, members in sorted(by_folder.items()):
        if len(members) < 2:
            continue
        members.sort(key=lambda m: (natural_key(m[0]), m[1]))
        made.append(
            await create_series(
                session,
                [image_id for _, image_id in members],
                name=Path(path).name or path,
                ordered=True,
                prune=False,
            )
        )
    if made:
        await prune_series(session)
    return made


async def apply_proposals(session: AsyncSession, proposals: Sequence[Proposal]) -> int:
    """Create the proposed series; images put into a series meanwhile are skipped.

    Returns the number of series created.
    """
    wanted = [i for p in proposals for i in p.image_ids]
    busy: set[int] = set()
    for start in range(0, len(wanted), _CHUNK):
        busy |= set(
            await session.scalars(
                select(CatalogImage.id).where(
                    CatalogImage.id.in_(wanted[start : start + _CHUNK]),
                    CatalogImage.series_id.is_not(None),
                )
            )
        )
    created = 0
    for proposal in proposals:
        ids = [i for i in proposal.image_ids if i not in busy]
        if len(ids) < 2:
            continue
        try:
            await create_series(
                session,
                ids,
                kind=proposal.kind,
                name=proposal.name,
                cover_id=proposal.cover_id,
                ordered=True,
                prune=False,
            )
        except SeriesError:
            continue
        busy.update(ids)
        created += 1
    await prune_series(session)
    log.info("created %d series from %d proposals", created, len(proposals))
    return created


async def _member_ids(session: AsyncSession, series_id: int) -> list[int]:
    """Return the images of a series in series order."""
    return list(
        await session.scalars(
            select(CatalogImage.id)
            .where(CatalogImage.series_id == series_id)
            .order_by(CatalogImage.series_pos.asc().nulls_last(), CatalogImage.id)
        )
    )


async def add_to_series(
    session: AsyncSession,
    series_id: int,
    image_ids: Sequence[int] = (),
    *,
    merge_ids: Sequence[int] = (),
    before_id: int | None = None,
) -> SeriesInfo:
    """Put images and the images of whole series into series ``series_id``.

    ``image_ids`` leave the series they were in; the series ``merge_ids`` are absorbed
    (and dissolve). New images come last, or before the member ``before_id``. The name
    and cover of the series stay. Raises :class:`SeriesError` for an unknown series or a
    ``before_id`` that is not a member.
    """
    if await session.get(CatalogSeries, series_id) is None:
        raise SeriesError(f"unknown series {series_id}")
    absorbed: list[int] = []
    for other in dict.fromkeys(merge_ids):
        if other == series_id:
            continue
        if await session.get(CatalogSeries, other) is None:
            raise SeriesError(f"unknown series {other}")
        absorbed += await _member_ids(session, other)
    known = set(
        await session.scalars(select(CatalogImage.id).where(CatalogImage.id.in_(list(image_ids))))
    )
    new = list(dict.fromkeys([*(i for i in image_ids if i in known), *absorbed]))
    current = await _member_ids(session, series_id)
    if before_id is not None and (before_id not in current or before_id in new):
        raise SeriesError(f"image {before_id} is not a place in series {series_id}")
    rest = [i for i in current if i not in set(new)]
    at = rest.index(before_id) if before_id is not None else len(rest)
    await _set_members(session, series_id, [*rest[:at], *new, *rest[at:]])
    await prune_series(session)
    info = await get_series(session, series_id)
    assert info is not None
    return info


async def move_in_series(
    session: AsyncSession, series_id: int, image_ids: Sequence[int], before_id: int | None = None
) -> None:
    """Move members of a series before the member ``before_id`` (``None``: to the end).

    The moved images keep their order among themselves. Raises :class:`SeriesError` for
    an unknown series or images that are not members.
    """
    if await session.get(CatalogSeries, series_id) is None:
        raise SeriesError(f"unknown series {series_id}")
    current = await _member_ids(session, series_id)
    moved = list(dict.fromkeys(image_ids))
    if not moved or not set(moved) <= set(current):
        raise SeriesError(f"images are not all in series {series_id}")
    if before_id is not None and (before_id not in current or before_id in moved):
        raise SeriesError(f"image {before_id} is not a place in series {series_id}")
    place = {image_id: n for n, image_id in enumerate(current)}
    moved.sort(key=place.__getitem__)
    rest = [i for i in current if i not in set(moved)]
    at = rest.index(before_id) if before_id is not None else len(rest)
    await _set_members(session, series_id, [*rest[:at], *moved, *rest[at:]])


async def split_series(
    session: AsyncSession, series_id: int, first_id: int, name: str | None = None
) -> SeriesInfo:
    """Split a series before the member ``first_id``: it and all after it form a new series.

    The new series has the kind of the old one. Raises :class:`SeriesError` for an unknown
    series, a ``first_id`` that is not a member or the first member, or a split that
    leaves only one image in the new series.
    """
    series = await session.get(CatalogSeries, series_id)
    if series is None:
        raise SeriesError(f"unknown series {series_id}")
    members = await _member_ids(session, series_id)
    if first_id not in members:
        raise SeriesError(f"image {first_id} is not in series {series_id}")
    at = members.index(first_id)
    if at == 0:
        raise SeriesError("the first image cannot start a split")
    tail = members[at:]
    if len(tail) < 2:
        raise SeriesError("a series needs at least two images: the split would leave one")
    new = CatalogSeries(
        name=(name or "").strip()[:200] or f"{series.name[:190]} (2)",
        kind=series.kind,
        cover_id=series.cover_id if series.cover_id in tail else tail[0],
    )
    session.add(new)
    await session.flush()
    await _set_members(session, new.id, tail)
    await prune_series(session)
    info = await get_series(session, new.id)
    assert info is not None
    return info


async def expand_stacks(session: AsyncSession, image_ids: Sequence[int]) -> list[int]:
    """Return ``image_ids`` followed by the other images of the series they belong to."""
    ids = list(dict.fromkeys(image_ids))
    found: set[int] = set()
    for start in range(0, len(ids), _CHUNK):
        in_series = select(CatalogImage.series_id).where(
            CatalogImage.id.in_(ids[start : start + _CHUNK]), CatalogImage.series_id.is_not(None)
        )
        found |= set(
            await session.scalars(
                select(CatalogImage.id).where(CatalogImage.series_id.in_(in_series))
            )
        )
    return ids + sorted(found - set(ids))


async def leave_series(session: AsyncSession, image_ids: Sequence[int]) -> int:
    """Take the images out of their series; return how many were in one."""
    ids = list(image_ids)
    result = await session.execute(
        update(CatalogImage)
        .where(CatalogImage.id.in_(ids), CatalogImage.series_id.is_not(None))
        .values(series_id=None, series_pos=None)
    )
    await prune_series(session)
    return result.rowcount or 0


async def dissolve_series(session: AsyncSession, series_id: int) -> int:
    """Delete a series (its images stay); return the number of images it had."""
    series = await session.get(CatalogSeries, series_id)
    if series is None:
        raise SeriesError(f"unknown series {series_id}")
    result = await session.execute(
        update(CatalogImage)
        .where(CatalogImage.series_id == series_id)
        .values(series_id=None, series_pos=None)
    )
    await session.delete(series)
    await session.flush()
    return result.rowcount or 0


async def change_series(
    session: AsyncSession, series_id: int, *, name: str | None = None, cover_id: int | None = None
) -> CatalogSeries:
    """Rename a series and/or choose its cover (one of its images)."""
    series = await session.get(CatalogSeries, series_id)
    if series is None:
        raise SeriesError(f"unknown series {series_id}")
    if name is not None:
        if not name.strip():
            raise SeriesError("the name must not be empty")
        series.name = name.strip()[:200]
    if cover_id is not None:
        member = await session.scalar(
            select(CatalogImage.series_id).where(CatalogImage.id == cover_id)
        )
        if member != series_id:
            raise SeriesError(f"image {cover_id} is not in series {series_id}")
        series.cover_id = cover_id
    await session.flush()
    return series


async def series_of_images(
    session: AsyncSession, image_ids: Sequence[int]
) -> dict[int, SeriesInfo]:
    """Return the series of each image that is in one."""
    if not image_ids:
        return {}
    member = aliased(CatalogImage)
    size = (
        select(func.count())
        .select_from(member)
        .where(member.series_id == CatalogSeries.id)
        .correlate(CatalogSeries)
        .scalar_subquery()
    )
    rows = await session.execute(
        select(
            CatalogImage.id,
            CatalogImage.series_pos,
            CatalogSeries.id,
            CatalogSeries.name,
            CatalogSeries.kind,
            CatalogSeries.cover_id,
            size,
        )
        .join(CatalogSeries, CatalogSeries.id == CatalogImage.series_id)
        .where(CatalogImage.id.in_(list(image_ids)))
    )
    return {
        image_id: SeriesInfo(sid, name, kind, count, cover, pos)
        for image_id, pos, sid, name, kind, cover, count in rows
    }


async def get_series(session: AsyncSession, series_id: int) -> SeriesInfo | None:
    """Return one series with its size."""
    series = await session.get(CatalogSeries, series_id)
    if series is None:
        return None
    count = await session.scalar(select(func.count()).where(CatalogImage.series_id == series_id))
    return SeriesInfo(series.id, series.name, series.kind, count or 0, series.cover_id)


#: sort orders of :func:`list_series`
SERIES_SORTS = ("name", "size", "date", "created")


#: peculiarities of a series: only two images, images in several folders, no (valid)
#: cover image, positions that are not 0, 1, 2 ... without gaps
SERIES_ISSUES = ("pair", "folders", "cover", "gaps")
#: the issues :func:`repair_series` can fix
REPAIRABLE_ISSUES = ("cover", "gaps")


def _stats() -> Subquery:
    """Return one row per series: size, time span, folders and a flag per issue."""
    size = func.count(CatalogImage.id)
    folders = func.count(func.distinct(CatalogImage.folder))
    pos = CatalogImage.series_pos
    cover_ok = func.coalesce(func.bool_or(CatalogImage.id == CatalogSeries.cover_id), False)
    in_order = func.coalesce(
        and_(func.count(func.distinct(pos)) == size, func.min(pos) == 0, func.max(pos) == size - 1),
        False,
    )
    return (
        select(
            CatalogSeries.id.label("id"),
            CatalogSeries.name.label("name"),
            CatalogSeries.kind.label("kind"),
            CatalogSeries.created_at.label("created_at"),
            size.label("size"),
            CatalogSeries.cover_id.label("cover_id"),
            func.min(CatalogImage.taken_at).label("first_taken"),
            func.max(CatalogImage.taken_at).label("last_taken"),
            folders.label("folders"),
            (size == 2).label("pair"),
            (folders > 1).label("many_folders"),
            (CatalogSeries.cover_id.is_(None) | ~cover_ok).label("no_cover"),
            (~in_order).label("gaps"),
        )
        .outerjoin(CatalogImage, CatalogImage.series_id == CatalogSeries.id)
        .group_by(CatalogSeries.id)
        .subquery()
    )


def _issue_flags(stats: Subquery) -> dict[str, ColumnElement[bool]]:
    return {
        "pair": stats.c.pair,
        "folders": stats.c.many_folders,
        "cover": stats.c.no_cover,
        "gaps": stats.c.gaps,
    }


async def list_series(
    session: AsyncSession,
    *,
    query: str | None = None,
    kind: str | None = None,
    issue: str | None = None,
    sort: str = "date",
    descending: bool = True,
    limit: int = 100,
    offset: int = 0,
) -> SeriesPage:
    """Return a page of all series with their size, time span and peculiarities.

    ``query`` matches the name (case-insensitive substring), ``kind`` is one of the
    ``SERIES_*`` kinds, ``issue`` one of :data:`SERIES_ISSUES` or ``"any"`` (only series
    with that peculiarity), ``sort`` one of :data:`SERIES_SORTS` (ties by id). Raises
    :class:`SeriesError` for an invalid ``sort``, ``kind`` or ``issue``.
    """
    if sort not in SERIES_SORTS:
        raise SeriesError(f"invalid sort {sort!r}")
    if kind is not None and kind not in SERIES_KINDS:
        raise SeriesError(f"invalid kind {kind!r}")
    if issue is not None and issue != "any" and issue not in SERIES_ISSUES:
        raise SeriesError(f"invalid issue {issue!r}")
    stats = _stats()
    flags = _issue_flags(stats)
    order = {
        "name": func.lower(stats.c.name),
        "size": stats.c.size,
        "date": stats.c.first_taken,
        "created": stats.c.created_at,
    }[sort]
    where = []
    if query and query.strip():
        needle = query.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        where.append(stats.c.name.ilike(f"%{needle}%", escape="\\"))
    if kind is not None:
        where.append(stats.c.kind == kind)
    if issue == "any":
        where.append(or_(*flags.values()))
    elif issue is not None:
        where.append(flags[issue])
    total = await session.scalar(select(func.count()).select_from(stats).where(*where))
    direction = order.desc().nulls_last() if descending else order.asc().nulls_last()
    rows = await session.execute(
        select(
            stats.c.id,
            stats.c.name,
            stats.c.kind,
            stats.c.size,
            stats.c.cover_id,
            stats.c.first_taken,
            stats.c.last_taken,
            stats.c.folders,
            *flags.values(),
        )
        .where(*where)
        .order_by(direction, stats.c.id)
        .limit(limit)
        .offset(offset)
    )
    names = list(flags)
    items = [
        SeriesSummary(*row[:8], issues=[n for n, on in zip(names, row[8:], strict=True) if on])
        for row in rows
    ]
    return SeriesPage(total or 0, items)


async def series_issue_counts(session: AsyncSession) -> dict[str, int]:
    """Return how many series show each peculiarity (:data:`SERIES_ISSUES`)."""
    stats = _stats()
    flags = _issue_flags(stats)
    row = (
        await session.execute(
            select(*(func.count().filter(flag) for flag in flags.values())).select_from(stats)
        )
    ).one()
    return dict(zip(flags, row, strict=True))


async def repair_series(session: AsyncSession, series_ids: Sequence[int] | None = None) -> int:
    """Renumber series with gaps and give series without a valid cover one.

    Only series with the issues in :data:`REPAIRABLE_ISSUES` are touched (``series_ids``
    narrows the renumbering down, ``None``: all; covers are checked for the whole catalog);
    returns how many series it renumbered. Series left with fewer than two
    images are dissolved on the way.
    """
    stats = _stats()
    found = select(stats.c.id).where(or_(stats.c.no_cover, stats.c.gaps))
    if series_ids is not None:
        found = found.where(stats.c.id.in_(list(series_ids)))
    ids = list(await session.scalars(found))
    for series_id in ids:
        await _set_members(session, series_id, await _member_ids(session, series_id))
    await prune_series(session)
    return len(ids)


async def dissolve_many(session: AsyncSession, series_ids: Sequence[int]) -> int:
    """Dissolve several series (their images stay); return the number of series dissolved.

    Unknown ids are skipped.
    """
    ids = list(dict.fromkeys(series_ids))
    if not ids:
        return 0
    known = list(await session.scalars(select(CatalogSeries.id).where(CatalogSeries.id.in_(ids))))
    await session.execute(
        update(CatalogImage)
        .where(CatalogImage.series_id.in_(known))
        .values(series_id=None, series_pos=None)
    )
    await session.execute(delete(CatalogSeries).where(CatalogSeries.id.in_(known)))
    await session.flush()
    return len(known)


async def merge_series(
    session: AsyncSession, target_id: int, series_ids: Sequence[int]
) -> SeriesInfo:
    """Absorb the series ``series_ids`` into ``target_id`` (name and cover of the target stay).

    Raises :class:`SeriesError` for an unknown series or when nothing but the target is given.
    """
    others = [i for i in dict.fromkeys(series_ids) if i != target_id]
    if not others:
        raise SeriesError("give at least one other series to merge")
    return await add_to_series(session, target_id, merge_ids=others)
