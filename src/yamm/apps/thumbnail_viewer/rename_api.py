"""Rename catalog files to one scheme of names (``/api/rename``, ``specs/umbenennen.md``).

A preview first (nothing changes), then a catalog job that plans again when it starts,
with the files left out and the names given by hand in the preview. Refused with file
protection and while upscales run. Runs are kept for good and can be taken back.
"""

import asyncio
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from yamm.apps.name_tagger.names import any_names, refresh
from yamm.apps.thumbnail_viewer import naming
from yamm.apps.thumbnail_viewer.deps import AppState, SessionDep, StateDep
from yamm.apps.thumbnail_viewer.files_api import refuse_while_upscaling, upscaling
from yamm.apps.thumbnail_viewer.manage_api import check_files_writable, job_out
from yamm.apps.thumbnail_viewer.models import CatalogRenameRun
from yamm.apps.thumbnail_viewer.renaming import (
    RenameError,
    RenameOptions,
    RenamePlan,
    RenameProgress,
    Row,
    plan_rename,
    revert_run,
    run_rename,
)
from yamm.apps.thumbnail_viewer.schemas import JobOut
from yamm.shared.catalog_profile import Feature, has_feature
from yamm.shared.jobs import Resumer
from yamm.shared.media_api import allowed_path

router = APIRouter(prefix="/api/rename", tags=["renaming"])

FILE_RENAME = "file-rename"
RENAME_REVERT = "rename-revert"

type Only = Literal["all", "changes", "numbered", "tags", "problems"]


class RenameRequest(BaseModel):
    """What to rename: a folder (``dir``) or catalog images (``image_ids``)."""

    dir: str | None = None
    recursive: bool = False
    image_ids: list[int] = Field(default_factory=list, max_length=500_000)
    drop_post_ids: bool = True
    drop_hashes: bool = True
    #: image id → stem given by hand
    overrides: dict[int, str] = Field(default_factory=dict)
    exclude: list[int] = Field(default_factory=list)


class RenamePreviewRequest(RenameRequest):
    """A page of the preview."""

    only: Only = "changes"
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=500, ge=1, le=5000)


class RenameRowOut(BaseModel):
    """A catalog image in the preview."""

    image_id: int
    folder: str
    old: str
    new: str
    reasons: list[str]
    problem: str | None
    excluded: bool


class RenameCountsOut(BaseModel):
    """Totals of the preview."""

    images: int
    changes: int
    unchanged: int
    numbered: int
    tags: int
    problems: int
    excluded: int
    files: int
    folders: int


class RenamePreviewOut(BaseModel):
    """What renaming would do; nothing changes."""

    label: str
    counts: RenameCountsOut
    #: rows matching ``only``, this page of them
    total: int
    rows: list[RenameRowOut]


class RenameRunOut(BaseModel):
    """A run of renaming."""

    id: int
    created_at: datetime
    label: str
    images: int
    files: int
    reverted_at: datetime | None
    result: dict[str, object] | None


def _options(body: RenameRequest) -> RenameOptions:
    return RenameOptions(
        drop_post_ids=body.drop_post_ids,
        drop_hashes=body.drop_hashes,
        overrides=dict(body.overrides),
        exclude=frozenset(body.exclude),
    )


async def _plan(state: AppState, body: RenameRequest) -> RenamePlan:
    """Check the request and plan it, raising the matching HTTP error."""
    if (body.dir is None) == (not body.image_ids):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "give dir or image_ids")
    directory = None
    if body.dir is not None:
        directory = await asyncio.to_thread(allowed_path, state.settings.media, body.dir)
        if not await asyncio.to_thread(directory.is_dir):
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"no directory: {directory}")
    async with state.session_factory() as session:
        try:
            return await plan_rename(
                session,
                directory=directory,
                recursive=body.recursive,
                image_ids=body.image_ids,
                options=_options(body),
            )
        except RenameError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc


def _shown(row: Row, only: Only) -> bool:
    match only:
        case "all":
            return True
        case "changes":
            return row.changes or row.problem is not None
        case "numbered":
            return naming.NUMBER in row.reasons
        case "tags":
            return naming.TAGS in row.reasons
        case "problems":
            return row.problem is not None


def _counts(plan: RenamePlan) -> RenameCountsOut:
    rows = plan.rows
    return RenameCountsOut(
        images=len(rows),
        changes=sum(r.changes for r in rows),
        unchanged=sum(not r.changes and r.problem is None and not r.excluded for r in rows),
        numbered=sum(naming.NUMBER in r.reasons and r.changes for r in rows),
        tags=sum(naming.TAGS in r.reasons and r.changes for r in rows),
        problems=sum(r.problem is not None for r in rows),
        excluded=sum(r.excluded for r in rows),
        files=plan.files,
        folders=sum(1 for f in plan.folders if f.steps),
    )


@router.post("/preview")
async def preview(body: RenamePreviewRequest, state: StateDep) -> RenamePreviewOut:
    """Show the new names of the images; nothing changes."""
    check_files_writable(state)
    plan = await _plan(state, body)
    rows = [r for r in plan.rows if _shown(r, body.only)]
    page = rows[body.offset : body.offset + body.limit]
    return RenamePreviewOut(
        label=plan.label,
        counts=_counts(plan),
        total=len(rows),
        rows=[
            RenameRowOut(
                image_id=r.image_id,
                folder=r.folder,
                old=r.old,
                new=r.new,
                reasons=r.reasons,
                problem=r.problem,
                excluded=r.excluded,
            )
            for r in page
        ],
    )


async def _tag_names_first(state: AppState) -> None:
    """Give the tags the old names give before they are gone (catalogs with names)."""
    if not has_feature(state.catalog, Feature.NAME_TAGS):
        return
    async with state.session_factory() as session:
        in_use = await any_names(session)
    if in_use:
        await refresh(state.session_factory)


@router.post("", status_code=status.HTTP_202_ACCEPTED)
async def rename(body: RenameRequest, state: StateDep) -> JobOut:
    """Rename the images in the background (see :mod:`.renaming`)."""
    check_files_writable(state)
    refuse_while_upscaling(state)
    await _plan(state, body)  # refuse right away what cannot work
    params = body.model_dump(mode="json")
    progress = RenameProgress()

    async def work() -> RenameProgress:
        if upscaling(state):
            raise RenameError("upscales are running: rename files when they are done")
        await _tag_names_first(state)
        try:
            plan = await _plan(state, RenameRequest.model_validate(params))
        except HTTPException as exc:
            raise RenameError(str(exc.detail)) from exc
        return await run_rename(state.session_factory, plan, progress)

    return job_out(state.jobs.submit(FILE_RENAME, params, work, progress=progress))


@router.get("/runs")
async def runs(session: SessionDep, limit: int = 100) -> list[RenameRunOut]:
    """List the runs, the latest first."""
    rows = await session.scalars(
        select(CatalogRenameRun).order_by(CatalogRenameRun.id.desc()).limit(min(limit, 1000))
    )
    return [
        RenameRunOut(
            id=r.id,
            created_at=r.created_at,
            label=r.label,
            images=r.images,
            files=r.files,
            reverted_at=r.reverted_at,
            result=r.result,
        )
        for r in rows
    ]


@router.post("/runs/{run_id}/revert", status_code=status.HTTP_202_ACCEPTED)
async def revert(run_id: int, state: StateDep, session: SessionDep) -> JobOut:
    """Rename the files of a run back in the background, where they still are as it left them."""
    check_files_writable(state)
    refuse_while_upscaling(state)
    run = await session.get(CatalogRenameRun, run_id)
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"no rename run {run_id}")
    if run.reverted_at is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "this run was taken back already")

    async def work() -> dict[str, object]:
        return await revert_run(state.session_factory, run_id)

    return job_out(state.jobs.submit(RENAME_REVERT, {"run_id": run_id}, work))


def resumers() -> dict[str, Resumer]:
    """Fail interrupted renames instead of repeating them (the user looks and tries again)."""
    return {FILE_RENAME: lambda job: None, RENAME_REVERT: lambda job: None}
