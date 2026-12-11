"""Detection of series: proposals among the images that are in no series yet (no changes)."""

import math
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import Result, select
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.duplicate_finder.models import ImageEmbedding
from yamm.apps.prompt_manager.models import Prompt, PromptImage
from yamm.apps.thumbnail_viewer.catalog import ImageFilter, image_id_query
from yamm.apps.thumbnail_viewer.models import (
    SERIES_AI_BATCH,
    SERIES_AI_VARIATION,
    SERIES_CAMERA,
    SERIES_SIMILAR,
    CatalogImage,
)
from yamm.apps.thumbnail_viewer.series.common import CHUNK, natural_key, when_text

#: most images one detection looks at
MAX_DETECT_IMAGES = 200_000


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


def _seeds(images: Sequence[Candidate]) -> str:
    seeds = sorted({i.seed for i in images if i.seed is not None})
    if not seeds:
        return ""
    return f" · Seed {seeds[0]}" if len(seeds) == 1 else f" · Seed {seeds[0]}–{seeds[-1]}"


def _name(kind: str, images: Sequence[Candidate]) -> str:
    first = images[0]
    match kind:
        case "camera":
            return f"{first.camera} · {when_text(first.taken_at)}"
        case "ai_batch":
            return f"Batch · {when_text(first.time, '%d.%m.%Y %H:%M')}{_seeds(images)}"
        case "ai_variation":
            return f"Variation{_seeds(images)} · {when_text(first.time, '%d.%m.%Y %H:%M')}"
        case _:
            return f"{Path(first.folder).name or first.folder} · {when_text(first.time)}"


def _proposal(kind: str, images: list[Candidate]) -> Proposal:
    return Proposal(kind, _name(kind, images)[:200], [i.id for i in images], _cover(images))


def _grouped[K](
    images: Iterable[Candidate], key: Callable[[Candidate], K]
) -> dict[K, list[Candidate]]:
    groups: dict[K, list[Candidate]] = defaultdict(list)
    for image in images:
        groups[key(image)].append(image)
    return groups


def _ai_time(i: Candidate) -> datetime:
    assert i.time is not None  # only dated images are grouped
    return i.time


def _taken(i: Candidate) -> datetime:
    assert i.taken_at is not None  # only images with a capture time are grouped
    return i.taken_at


def _ai_order(i: Candidate) -> tuple[datetime, int, str]:
    return _ai_time(i), i.seed if i.seed is not None else 0, i.filename


def propose_ai(images: Sequence[Candidate], options: DetectOptions) -> list[Proposal]:
    """Find batches (one prompt, several seeds), then variations (one seed) among the rest."""
    dated = [i for i in images if i.has_prompt and i.time is not None]
    proposals: list[Proposal] = []
    taken: set[int] = set()
    batches = _grouped(dated, lambda i: (i.folder, i.model, i.prompt_hash, i.width, i.height))
    for group in batches.values():
        for run in _runs(sorted(group, key=_ai_order), _ai_time, options.ai_gap):
            if len(run) >= options.min_images:
                proposals.append(_proposal(SERIES_AI_BATCH, run))
                taken.update(i.id for i in run)
    rest = [i for i in dated if i.id not in taken and i.seed is not None]
    for group in _grouped(rest, lambda i: (i.folder, i.model, i.seed)).values():
        proposals.extend(
            _proposal(SERIES_AI_VARIATION, run)
            for run in _runs(sorted(group, key=_ai_order), _ai_time, options.ai_gap)
            if len(run) >= options.min_images
        )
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
        runs += [run for run in _runs(ordered, _taken, gap) if len(run) >= options.min_images]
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
    # SQLAlchemy types rows of at most 10 columns
    rows: Result[*tuple[Any, ...]] = await session.execute(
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
    for start in range(0, len(paths), CHUNK):
        rows = await session.execute(
            select(ImageEmbedding.file_path, ImageEmbedding.embedding).where(
                ImageEmbedding.file_path.in_(paths[start : start + CHUNK])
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
