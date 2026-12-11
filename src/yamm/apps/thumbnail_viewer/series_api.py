"""Series endpoints (``/api/catalog/series``): create, change, dissolve and detect series."""

from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import asdict
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status

from yamm.apps.thumbnail_viewer.deps import SessionDep
from yamm.apps.thumbnail_viewer.filters import to_filter
from yamm.apps.thumbnail_viewer.schemas import (
    SeriesAdd,
    SeriesApply,
    SeriesChange,
    SeriesCountOut,
    SeriesCreate,
    SeriesDetectionOut,
    SeriesDetectRequest,
    SeriesDissolveMany,
    SeriesFromFolder,
    SeriesImagesOut,
    SeriesIssuesOut,
    SeriesLeave,
    SeriesListOut,
    SeriesMerge,
    SeriesMove,
    SeriesOut,
    SeriesProposalIn,
    SeriesRepair,
    SeriesSplit,
    SeriesStacks,
    SeriesSummaryOut,
)
from yamm.apps.thumbnail_viewer.series import (
    DetectOptions,
    Proposal,
    SeriesError,
    add_to_series,
    apply_proposals,
    change_series,
    create_series,
    detect_series,
    dissolve_many,
    dissolve_series,
    expand_stacks,
    get_series,
    leave_series,
    list_series,
    merge_series,
    move_in_series,
    repair_series,
    series_from_folder,
    series_issue_counts,
    split_series,
)

router = APIRouter(prefix="/api/catalog/series", tags=["series"])

#: most proposals one detection returns
MAX_PROPOSALS = 2000


@contextmanager
def _series_errors() -> Generator[None]:
    """Translate series exceptions into HTTP errors."""
    try:
        yield
    except SeriesError as exc:
        code = status.HTTP_404_NOT_FOUND if "unknown" in str(exc) else 422
        raise HTTPException(code, str(exc)) from exc


async def _out(session: SessionDep, series_id: int) -> SeriesOut:
    info = await get_series(session, series_id)
    if info is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"unknown series {series_id}")
    return SeriesOut(**asdict(info))


@router.get("")
async def overview(
    session: SessionDep,
    q: Annotated[str | None, Query(max_length=200)] = None,
    kind: Annotated[str | None, Query(max_length=16)] = None,
    issue: Annotated[str | None, Query(max_length=16)] = None,
    sort: Annotated[str, Query(max_length=16)] = "date",
    descending: bool = True,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> SeriesListOut:
    """List all series with size, time span and peculiarities (search, filter, sort, paging)."""
    with _series_errors():
        page = await list_series(
            session,
            query=q,
            kind=kind,
            issue=issue,
            sort=sort,
            descending=descending,
            limit=limit,
            offset=offset,
        )
    return SeriesListOut(
        total=page.total, items=[SeriesSummaryOut(**asdict(item)) for item in page.items]
    )


@router.post("", status_code=status.HTTP_201_CREATED)
async def create(body: SeriesCreate, session: SessionDep) -> SeriesOut:
    """Make a series of the images (ordered by capture time; they leave old series)."""
    with _series_errors():
        series = await create_series(session, body.image_ids, name=body.name)
    return await _out(session, series.id)


@router.post("/folder")
async def from_folder(body: SeriesFromFolder, session: SessionDep) -> SeriesCountOut:
    """Make a series of each folder's images (named after the folder, by file name)."""
    return SeriesCountOut(
        count=len(await series_from_folder(session, body.folder, recursive=body.recursive))
    )


@router.post("/detect")
async def detect(body: SeriesDetectRequest, session: SessionDep) -> SeriesDetectionOut:
    """Propose series among the filtered images that are in no series (changes nothing)."""
    options = DetectOptions(
        camera_gap=body.camera_gap,
        ai_gap=body.ai_gap if body.check_ai_gap else None,
        max_distance=body.max_distance if body.check_look else None,
        min_images=body.min_images,
    )
    found = await detect_series(session, to_filter(body.filter), options)
    return SeriesDetectionOut(
        images=found.images,
        total=len(found.proposals),
        proposals=[
            SeriesProposalIn.model_validate(asdict(p)) for p in found.proposals[:MAX_PROPOSALS]
        ],
    )


@router.post("/apply")
async def apply(body: SeriesApply, session: SessionDep) -> SeriesCountOut:
    """Create the chosen proposals of a detection."""
    proposals = [
        Proposal(p.kind, p.name, list(dict.fromkeys(p.image_ids)), p.cover_id)
        for p in body.proposals
    ]
    return SeriesCountOut(count=await apply_proposals(session, proposals))


@router.post("/leave")
async def leave(body: SeriesLeave, session: SessionDep) -> SeriesCountOut:
    """Take images out of their series (a series left with one image is dissolved)."""
    return SeriesCountOut(count=await leave_series(session, body.image_ids))


@router.get("/issues")
async def issues(session: SessionDep) -> SeriesIssuesOut:
    """Count the series with each peculiarity (pair, folders, cover, gaps)."""
    return SeriesIssuesOut(**await series_issue_counts(session))


@router.post("/repair")
async def repair(body: SeriesRepair, session: SessionDep) -> SeriesCountOut:
    """Renumber series with gaps and give series without a valid cover one."""
    return SeriesCountOut(count=await repair_series(session, body.series_ids))


@router.post("/merge")
async def merge(body: SeriesMerge, session: SessionDep) -> SeriesOut:
    """Absorb series into the target series (its name and cover stay)."""
    with _series_errors():
        await merge_series(session, body.target_id, body.series_ids)
    return await _out(session, body.target_id)


@router.post("/dissolve")
async def dissolve_many_series(body: SeriesDissolveMany, session: SessionDep) -> SeriesCountOut:
    """Dissolve several series at once; their images stay in the catalog."""
    return SeriesCountOut(count=await dissolve_many(session, body.series_ids))


@router.get("/{series_id}")
async def series(series_id: int, session: SessionDep) -> SeriesOut:
    """Return one series with its size."""
    return await _out(session, series_id)


@router.patch("/{series_id}")
async def change(series_id: int, body: SeriesChange, session: SessionDep) -> SeriesOut:
    """Rename a series and/or choose its cover image."""
    with _series_errors():
        await change_series(session, series_id, name=body.name, cover_id=body.cover_id)
    return await _out(session, series_id)


@router.delete("/{series_id}")
async def dissolve(series_id: int, session: SessionDep) -> SeriesCountOut:
    """Dissolve a series; its images stay in the catalog."""
    with _series_errors():
        return SeriesCountOut(count=await dissolve_series(session, series_id))


@router.post("/stacks")
async def stacks(body: SeriesStacks, session: SessionDep) -> SeriesImagesOut:
    """Return the images and every other image of the series they belong to."""
    return SeriesImagesOut(
        image_ids=await expand_stacks(session, body.image_ids, in_place=body.in_place)
    )


@router.post("/{series_id}/add")
async def add(series_id: int, body: SeriesAdd, session: SessionDep) -> SeriesOut:
    """Put images and whole series into a series (they leave their old ones)."""
    with _series_errors():
        await add_to_series(
            session, series_id, body.image_ids, merge_ids=body.merge_ids, before_id=body.before_id
        )
    return await _out(session, series_id)


@router.post("/{series_id}/move")
async def move(series_id: int, body: SeriesMove, session: SessionDep) -> SeriesOut:
    """Move members of a series to another place in it."""
    with _series_errors():
        await move_in_series(session, series_id, body.image_ids, body.before_id)
    return await _out(session, series_id)


@router.post("/{series_id}/split", status_code=status.HTTP_201_CREATED)
async def split(series_id: int, body: SeriesSplit, session: SessionDep) -> SeriesOut:
    """Split a series before a member; the new series is returned."""
    with _series_errors():
        info = await split_series(session, series_id, body.first_id, body.name)
    return SeriesOut(**asdict(info))
