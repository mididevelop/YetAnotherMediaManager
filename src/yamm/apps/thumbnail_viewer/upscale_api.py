"""Upscaling endpoints (``/api/upscale``): queue catalog images or files for Upscayl.

Batches run on their own job queue, one image at a time, and survive a restart.
"""

import asyncio
from collections import Counter
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.thumbnail_viewer.deps import (
    AppState,
    SessionDep,
    StateDep,
)
from yamm.apps.thumbnail_viewer.models import CatalogImage
from yamm.apps.thumbnail_viewer.schemas import (
    UpscaleItemOut,
    UpscaleJobOut,
    UpscaleOptionsOut,
    UpscaleOut,
    UpscaleRequest,
)
from yamm.apps.upscaler.batch import (
    ItemStatus,
    UpscaleBatch,
    UpscaleItem,
    plan_batch,
    run_batch_async,
)
from yamm.apps.upscaler.commands import SCALES
from yamm.apps.upscaler.models import UpscaleResult
from yamm.apps.upscaler.remote import AgentClient
from yamm.apps.upscaler.runner import UpscaleError, resolve_binary
from yamm.apps.upscaler.settings import UpscalerSettings
from yamm.apps.upscaler.store import existing, record_upscales, upscales_of
from yamm.shared.jobs import Job, Resumer, Work
from yamm.shared.media_api import allowed_path

router = APIRouter(prefix="/api/upscale", tags=["upscale"])


def upscale_out(result: UpscaleResult) -> UpscaleOut:
    """Convert a stored upscale result."""
    return UpscaleOut(
        id=result.id,
        name=Path(result.output_path).name,
        model=result.model,
        scale=result.scale,
        url=f"/api/upscale/results/{result.id}/file",
    )


async def upscales_by_image(
    session: AsyncSession, images: list[CatalogImage]
) -> dict[int, list[UpscaleOut]]:
    """Return the existing upscaled versions of ``images`` by image id."""
    found = await upscales_of(session, [i.path for i in images])
    found = await asyncio.to_thread(existing, found)
    return {i.id: [upscale_out(r) for r in found.get(i.path, [])] for i in images}


def _upscale_options(settings: UpscalerSettings) -> UpscaleOptionsOut:
    """Check binary and model, or ask the upscale agent (blocking)."""
    if (agent := settings.agent) is not None:
        return _agent_options(settings, agent)
    defaults = settings.defaults
    models = settings.models()
    reason = None
    try:
        resolve_binary(defaults.binary)
    except UpscaleError as exc:
        reason = str(exc)
    if reason is None and models and defaults.model not in models:
        reason = f"model {defaults.model!r} not found in {defaults.models_dir}"
    return UpscaleOptionsOut(
        available=reason is None,
        reason=reason,
        models=models or [defaults.model],
        model=defaults.model,
        scale=defaults.scale,
        scales=sorted(SCALES),
        output_dir=str(settings.output_dir),
    )


def _agent_options(settings: UpscalerSettings, agent: AgentClient) -> UpscaleOptionsOut:
    """Options reported by the upscale agent (binary, models and GPU are its own)."""
    defaults = settings.defaults
    try:
        status_ = agent.status()
    except UpscaleError as exc:
        return UpscaleOptionsOut(
            available=False,
            reason=f"{exc} (start it natively: uv run yamm-upscale-agent)",
            models=[defaults.model],
            model=defaults.model,
            scale=defaults.scale,
            scales=sorted(SCALES),
            output_dir=str(settings.output_dir),
        )
    return UpscaleOptionsOut(
        available=bool(status_["available"]),
        reason=status_["reason"],
        models=list(status_["models"]),
        model=str(status_["model"]),
        scale=int(status_["scale"]),
        scales=sorted(SCALES),
        output_dir=str(settings.output_dir),
    )


def _upscale_job_out(job: Job) -> UpscaleJobOut:
    items = (job.snapshot()[0] or {}).get("items", [])
    counts = Counter(item["status"] for item in items)
    current = next((i for i in items if i["status"] == ItemStatus.RUNNING), None)
    return UpscaleJobOut(
        id=job.id,
        status=job.status,
        error=job.error,
        created_at=job.created_at,
        started_at=job.started_at,
        finished_at=job.finished_at,
        model=job.params["model"],
        scale=job.params["scale"],
        output_dir=job.params["output_dir"],
        total=len(items),
        finished=sum(counts[s] for s in FINISHED_ITEMS),
        done=counts[ItemStatus.DONE],
        skipped=counts[ItemStatus.SKIPPED],
        failed=counts[ItemStatus.FAILED],
        current=current["command"]["input_path"] if current else None,
        items=[
            UpscaleItemOut(
                input=item["command"]["input_path"],
                output=item["command"]["output_path"],
                status=item["status"],
                error=item["error"],
                seconds=item["seconds"],
            )
            for item in items
        ],
    )


FINISHED_ITEMS = (ItemStatus.DONE, ItemStatus.SKIPPED, ItemStatus.FAILED)


def _upscale_work(state: AppState, batch: UpscaleBatch) -> Work:
    """Run ``batch`` and record every finished image (marks/links in the catalog)."""

    async def record(item: UpscaleItem) -> None:
        if item.status is ItemStatus.DONE:
            async with state.session_factory() as s, s.begin():
                await record_upscales(s, [item])

    settings = state.settings.upscaler
    return lambda: run_batch_async(
        batch, settings.timeout, on_item=record, runner=settings.run_async
    )


def _resume_upscale(state: AppState, job: Job) -> Work:
    """Continue an interrupted batch: only images that were not finished run again."""
    settings = state.settings.upscaler
    items = []
    for stored in (job.progress or {}).get("items", []):
        cmd = stored["command"]
        status_ = ItemStatus(stored["status"])
        items.append(
            UpscaleItem(
                settings.command(
                    Path(cmd["input_path"]),
                    Path(cmd["output_path"]),
                    model=cmd["model"],
                    scale=cmd["scale"],
                    output_format=cmd["output_format"],
                ),
                status=ItemStatus.PENDING if status_ is ItemStatus.RUNNING else status_,
                error=stored["error"],
                seconds=stored["seconds"],
            )
        )
    job.progress = UpscaleBatch(items)
    return _upscale_work(state, job.progress)


def resumers(state: AppState) -> dict[str, Resumer]:
    """Resumers of the upscale queue (see :meth:`JobRunner.restore`)."""
    return {"upscale": lambda job: _resume_upscale(state, job)}


async def _upscale_inputs(
    state: AppState, session: AsyncSession, body: UpscaleRequest
) -> list[Path]:
    """Resolve catalog ids and media paths to files (404/403 for unknown or foreign ones)."""
    inputs: list[Path] = []
    if body.image_ids:
        rows = await session.execute(
            select(CatalogImage.id, CatalogImage.path).where(CatalogImage.id.in_(body.image_ids))
        )
        by_id = {image_id: Path(path) for image_id, path in rows}
        if missing := sorted(set(body.image_ids) - set(by_id)):
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"unknown images: {missing}")
        inputs += [by_id[i] for i in body.image_ids]
    media = state.settings.media
    inputs += [allowed_path(media, raw, image=True) for raw in body.paths]
    if not inputs:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "no images given")
    return inputs


@router.get("/options")
async def upscale_options(state: StateDep) -> UpscaleOptionsOut:
    """Return models, defaults and whether Upscayl can run at all."""
    return await asyncio.to_thread(_upscale_options, state.settings.upscaler)


@router.post("", status_code=status.HTTP_202_ACCEPTED)
async def start_upscale(
    body: UpscaleRequest, state: StateDep, session: SessionDep
) -> UpscaleJobOut:
    """Queue images for upscaling; jobs run one after another, one image at a time."""
    settings = state.settings.upscaler
    inputs = await _upscale_inputs(state, session, body)
    overrides = {k: v for k, v in (("model", body.model), ("scale", body.scale)) if v is not None}
    if body.model is not None:
        models = await asyncio.to_thread(settings.models)
        if models and body.model not in models:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, f"unknown model {body.model!r}"
            )
    try:
        batch = await asyncio.to_thread(
            lambda: plan_batch(inputs, settings, overwrite=body.overwrite, **overrides)
        )
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    template = batch.items[0].command
    job = state.upscale_jobs.submit(
        "upscale",
        {
            "images": len(batch.items),
            "model": template.model,
            "scale": template.scale,
            "output_dir": str(template.output_path.parent),
        },
        _upscale_work(state, batch),
        progress=batch,
    )
    return _upscale_job_out(job)


@router.get("")
async def upscale_jobs(state: StateDep) -> list[UpscaleJobOut]:
    """Return known upscale jobs, newest first."""
    return [_upscale_job_out(job) for job in state.upscale_jobs.list()]


@router.get("/images")
async def upscales_of_images(
    session: SessionDep,
    ids: Annotated[list[int], Query(max_length=1000)] = [],  # noqa: B006
) -> dict[int, list[UpscaleOut]]:
    """Return the upscaled versions of catalog images (to refresh marks after a job)."""
    images = list(
        (await session.scalars(select(CatalogImage).where(CatalogImage.id.in_(ids)))).all()
    )
    return await upscales_by_image(session, images)


@router.get("/results/{result_id}/file")
async def upscale_file(result_id: int, session: SessionDep) -> FileResponse:
    """Return an upscaled image (wherever it was written, e.g. by ``yamm-upscale -o``)."""
    result = await session.get(UpscaleResult, result_id)
    if result is None or not await asyncio.to_thread(Path(result.output_path).is_file):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "upscaled file not found")
    return FileResponse(result.output_path)


@router.get("/{job_id}")
async def upscale_job(job_id: str, state: StateDep) -> UpscaleJobOut:
    """Return one upscale job with per-file progress."""
    if (job := state.upscale_jobs.get(job_id)) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown job")
    return _upscale_job_out(job)
