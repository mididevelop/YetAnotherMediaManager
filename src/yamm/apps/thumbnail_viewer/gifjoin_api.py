"""Join animated GIF snippets into one GIF (``/api/catalog/gifjoin``).

``POST /propose`` reads the first and last frames of the chosen GIFs and proposes the order in
which they continue each other (:mod:`yamm.shared.gifjoin`); ``POST /`` joins them in the
confirmed order as a job. The result is a new catalog image next to the first snippet
(``<name>_merged.gif``; below the upscaler's output folder when the catalog protects its
files) with the tags, rating, colour labels and texts of the first snippet. The snippets stay.
"""

import asyncio
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from yamm.apps.thumbnail_viewer.deps import AppState, SessionDep, StateDep, check_feature
from yamm.apps.thumbnail_viewer.folder_import import import_folder
from yamm.apps.thumbnail_viewer.manage_api import queue_analysis
from yamm.apps.thumbnail_viewer.models import (
    SOURCE_USER,
    CatalogImage,
    CatalogImageTag,
)
from yamm.shared.catalog_profile import Feature, has_feature
from yamm.shared.gifjoin import (
    Edges,
    GifJoinError,
    edge_frame,
    merge_gifs,
    order_snippets,
    read_edges,
)
from yamm.shared.jobs import CancelToken, Job, JobStatus


def _require_enabled(state: StateDep) -> None:
    """Answer 404 while the experimental feature is switched off (``<GifJoin> Enabled``).

    In a catalog type without GIF joining the answer is 403.
    """
    if not state.settings.gifjoin:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "GIF joining is switched off")
    check_feature(state, Feature.GIFJOIN)


router = APIRouter(prefix="/api/catalog/gifjoin", tags=["gifjoin"])
enabled = [Depends(_require_enabled)]


@router.get("/status")
async def gifjoin_status(state: StateDep) -> dict[str, bool]:
    """Tell whether the experimental GIF joining is on (and offered by the catalog type)."""
    return {"enabled": state.settings.gifjoin and has_feature(state.catalog, Feature.GIFJOIN)}


#: job kind of joining GIFs
GIFJOIN = "gifjoin"
#: tried one after the other when the name is taken (``name_merged``, ``name_merged2``, ...)
MAX_NAMES = 1000
#: fields of the first snippet the joined image inherits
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


class GifPieceOut(BaseModel):
    """One GIF of a proposal."""

    id: int
    filename: str
    frames: int
    #: running time in milliseconds
    duration: int
    width: int
    height: int


class GifSeamOut(BaseModel):
    """The join of two neighbours: how well the second continues the first."""

    first_id: int
    second_id: int
    #: 0 is a perfect continuation; larger is worse
    cost: float
    sure: bool


class GifProposalOut(BaseModel):
    """The proposed order of the chosen GIFs."""

    pieces: list[GifPieceOut]
    seams: list[GifSeamOut]


class GifProposeIn(BaseModel):
    """Catalog images to put in order."""

    image_ids: list[int] = Field(min_length=2, max_length=200)


class GifMergeIn(BaseModel):
    """Catalog images in the confirmed order."""

    image_ids: list[int] = Field(min_length=2, max_length=200)
    #: name of the new file without extension; empty: ``<first>_merged``
    name: Annotated[str | None, Field(pattern=r"^[^/\\\x00]{1,200}$")] = None


class GifMergeJobOut(BaseModel):
    """State of a join."""

    id: str
    status: JobStatus
    progress: float = 0.0
    error: str | None = None
    #: the new catalog image once the job is done
    image_id: int | None = None
    filename: str | None = None


@dataclass(slots=True)
class GifJoinProgress:
    """Live state of one join."""

    fraction: float = 0.0


@lru_cache(maxsize=1024)
def _edges(path: str, mtime_ns: int) -> Edges:
    """Read the edges of a GIF; the modification time makes changed files miss the cache."""
    return read_edges(Path(path))


def _read_all(paths: list[Path]) -> tuple[list[Edges], list[str]]:
    edges: list[Edges] = []
    problems: list[str] = []
    for path in paths:
        try:
            edges.append(_edges(str(path), path.stat().st_mtime_ns))
        except (GifJoinError, OSError) as exc:
            problems.append(str(exc))
    return edges, problems


async def _gifs(session: AsyncSession, ids: list[int]) -> list[CatalogImage]:
    """Return the catalog images in the order of ``ids`` or raise 404/422."""
    if len(set(ids)) != len(ids):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "ein Bild doppelt gewählt")
    rows = {
        image.id: image
        for image in (
            await session.scalars(select(CatalogImage).where(CatalogImage.id.in_(ids)))
        ).all()
    }
    if missing := sorted(set(ids) - set(rows)):
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"unknown images: {missing}")
    images = [rows[i] for i in ids]
    if wrong := [i.filename for i in images if Path(i.path).suffix.lower() != ".gif"]:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"Nur GIFs lassen sich zusammenführen, bitte abwählen: {', '.join(wrong)}",
        )
    if gone := [i.filename for i in images if i.missing]:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"Datei fehlt, bitte abwählen: {', '.join(gone)}",
        )
    return images


def _same_size(images: list[CatalogImage], edges: list[Edges]) -> None:
    if len({e.size for e in edges}) > 1:
        sizes = "; ".join(
            f"{i.filename} {e.size[0]}×{e.size[1]}" for i, e in zip(images, edges, strict=True)
        )
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"Die GIFs haben unterschiedliche Größen ({sizes}), sie lassen sich nicht verbinden.",
        )


@router.post("/propose", dependencies=enabled)
async def propose(body: GifProposeIn, session: SessionDep) -> GifProposalOut:
    """Propose the order in which the chosen GIFs continue each other."""
    images = await _gifs(session, body.image_ids)
    edges, problems = await asyncio.to_thread(_read_all, [Path(i.path) for i in images])
    if problems:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "; ".join(problems))
    _same_size(images, edges)
    proposal = order_snippets(edges)
    return GifProposalOut(
        pieces=[
            GifPieceOut(
                id=images[i].id,
                filename=images[i].filename,
                frames=edges[i].frames,
                duration=edges[i].duration,
                width=edges[i].size[0],
                height=edges[i].size[1],
            )
            for i in proposal.order
        ],
        seams=[
            GifSeamOut(
                first_id=images[s.first].id,
                second_id=images[s.second].id,
                cost=s.cost,
                sure=s.sure,
            )
            for s in proposal.seams
        ],
    )


@router.get("/{image_id}/frame", dependencies=enabled)
async def frame(
    image_id: int,
    session: SessionDep,
    which: Annotated[str, Query(pattern="^(first|last)$")] = "first",
    size: Annotated[int, Query(ge=32, le=1024)] = 320,
) -> Response:
    """Return the first or last frame of a GIF (to judge how two snippets fit together)."""
    (image,) = await _gifs(session, [image_id])
    try:
        data = await asyncio.to_thread(
            edge_frame, Path(image.path), last=which == "last", size=size
        )
    except GifJoinError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    return Response(data, media_type="image/webp", headers={"Cache-Control": "max-age=3600"})


def _target(state: AppState, first: Path, name: str | None) -> Path:
    """Return the free path of the joined file."""
    folder = state.settings.upscaler.output_dir if state.catalog.protect_files else first.parent
    stem = name or f"{first.stem}_merged"
    for number in range(1, MAX_NAMES):
        candidate = folder / f"{stem}{'' if number == 1 else number}.gif"
        if not candidate.exists():
            return candidate
    raise HTTPException(status.HTTP_409_CONFLICT, "kein freier Dateiname")


async def _inherit(
    factory: async_sessionmaker[AsyncSession], source_id: int, target_path: Path
) -> int:
    """Give the image of ``target_path`` the tags and fields of ``source_id``; return its id."""
    async with factory() as session:
        new = await session.scalar(
            select(CatalogImage).where(CatalogImage.path == str(target_path))
        )
        source = await session.get(CatalogImage, source_id)
        if new is None:
            raise GifJoinError(f"{target_path.name}: nicht in den Katalog aufgenommen")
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


def _work(
    state: AppState,
    sources: list[Path],
    first_id: int,
    target: Path,
    progress: GifJoinProgress,
    token: CancelToken,
):  # noqa: ANN202
    factory = state.session_factory

    async def work() -> dict[str, int | str]:
        def set_fraction(value: float) -> None:
            progress.fraction = value

        await asyncio.to_thread(merge_gifs, sources, target, set_fraction, token.check)
        await import_folder(factory, target.parent, files=[target])
        image_id = await _inherit(factory, first_id, target)
        queue_analysis(state)
        return {"image_id": image_id, "filename": target.name}

    return work


def _job_out(job: Job) -> GifMergeJobOut:
    progress = job.progress.fraction if isinstance(job.progress, GifJoinProgress) else 0.0
    result = job.result if isinstance(job.result, dict) else {}
    return GifMergeJobOut(
        id=job.id,
        status=job.status,
        progress=1.0 if job.status is JobStatus.DONE else progress,
        error=job.error,
        image_id=result.get("image_id"),
        filename=result.get("filename"),
    )


def _find(state: AppState, job_id: str) -> Job:
    job = next((j for j in state.gifjoin_jobs.list() if j.id == job_id), None)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown job")
    return job


@router.post("", status_code=status.HTTP_202_ACCEPTED, dependencies=enabled)
async def start_merge(body: GifMergeIn, state: StateDep, session: SessionDep) -> GifMergeJobOut:
    """Join the chosen GIFs, in this order, into a new catalog image (background job)."""
    images = await _gifs(session, body.image_ids)
    edges, problems = await asyncio.to_thread(_read_all, [Path(i.path) for i in images])
    if problems:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "; ".join(problems))
    _same_size(images, edges)
    sources = [Path(i.path) for i in images]
    target = _target(state, sources[0], body.name)
    target.parent.mkdir(parents=True, exist_ok=True)
    progress, token = GifJoinProgress(), CancelToken()
    job = state.gifjoin_jobs.submit(
        GIFJOIN,
        {"image_ids": body.image_ids, "target": str(target)},
        _work(state, sources, images[0].id, target, progress, token),
        progress=progress,
        cancel_token=token,
    )
    return _job_out(job)


@router.get("/{job_id}", dependencies=enabled)
async def get_merge(job_id: str, state: StateDep) -> GifMergeJobOut:
    """Return the state of a join."""
    return _job_out(_find(state, job_id))


@router.post("/{job_id}/cancel", dependencies=enabled)
async def cancel_merge(job_id: str, state: StateDep) -> GifMergeJobOut:
    """Stop a join."""
    job = _find(state, job_id)
    state.gifjoin_jobs.cancel(job.id)
    return _job_out(job)
