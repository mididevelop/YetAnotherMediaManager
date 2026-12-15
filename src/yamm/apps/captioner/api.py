# The router factory's dependency aliases (``Annotated[..., Depends(arg)]``) use its own
# arguments, so they cannot be module-level type aliases; FastAPI resolves them at runtime.
# pyright: reportInvalidTypeForm=false
"""Router of the image captioner (``/api/captions``), hosted by the thumbnail viewer."""

from collections.abc import AsyncIterator, Callable
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.captioner.jobs import (
    CAPTIONS,
    CAPTIONS_MISSING,
    PROMPT_CONVERSIONS,
    TAG_PROPOSALS,
    TOPIC_NAMES,
    ImageCaptioner,
)
from yamm.apps.captioner.schemas import (
    CaptionJobOut,
    CaptionProgressOut,
    CaptionRequest,
    CaptionResultOut,
    CaptionStatusOut,
    ConversionJobOut,
    ConversionRequest,
    TagProposalRequest,
    TopicNamesRequest,
)
from yamm.apps.captioner.service import CaptionOptions
from yamm.apps.prompt_manager.convert import Target
from yamm.apps.semantic_search.clusters import unnamed_clusters
from yamm.shared.jobs import Job


def job_out(job: Job) -> CaptionJobOut:
    """Describe a captioning job (live, or restored from the database)."""
    progress, result = job.snapshot()
    return CaptionJobOut(
        id=job.id,
        status=job.status,
        params=job.params,
        created_at=job.created_at,
        started_at=job.started_at,
        finished_at=job.finished_at,
        error=job.error,
        progress=_progress_out(progress),
        result=CaptionResultOut.model_validate(result) if result else None,
        cancellable=job.cancellable,
    )


def _progress_out(progress: dict[str, Any] | None) -> CaptionProgressOut | None:
    if not progress:
        return None
    ids = progress.get("image_ids") or []
    fields = {k: v for k, v in progress.items() if k != "image_ids"}
    return CaptionProgressOut.model_validate(fields | {"total": len(ids)})


def conversion_out(job: Job) -> ConversionJobOut:
    """Describe a prompt conversion job."""
    progress, _ = job.snapshot()
    progress = progress or {}
    return ConversionJobOut(
        id=job.id,
        status=job.status,
        error=job.error,
        phase=str(progress.get("phase", "queued")),
        saved=list(progress.get("saved", [])),
        targets=[str(t) for t in progress.get("targets", [])],
    )


#: refusal of a new job in a catalog type without the model (``specs/katalogtyp.md``)
MODEL_NOT_OFFERED = "the catalog does not offer the vision-language model (catalog type)"


def _always() -> bool:
    return True


def create_router(
    get_captioner: Callable[..., ImageCaptioner],
    get_session: Callable[..., AsyncIterator[AsyncSession]],
    prompts_offered: Callable[..., bool] = _always,
    model_offered: Callable[..., bool] = _always,
) -> APIRouter:
    """Build the ``/api/captions`` router on the host app's dependencies.

    ``prompts_offered`` tells whether the catalog in use offers prompts: without them the
    prompt is no hint for the captions and prompts cannot be converted (403).
    ``model_offered`` whether it offers the model at all: without it the status says
    unavailable and every new job is refused (403).
    """
    router = APIRouter(prefix="/api/captions", tags=["captions"])
    captioner_dep = Annotated[ImageCaptioner, Depends(get_captioner)]
    session_dep = Annotated[AsyncSession, Depends(get_session, scope="function")]
    prompts_dep = Annotated[bool, Depends(prompts_offered)]
    model_dep = Annotated[bool, Depends(model_offered)]

    def startable(captioner: ImageCaptioner, model: bool) -> None:
        """Refuse a new job: 403 for a catalog type without the model, 503 without it."""
        if not model:
            raise HTTPException(status.HTTP_403_FORBIDDEN, MODEL_NOT_OFFERED)
        if not captioner.available:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, CAPTIONS_MISSING)

    def captioning(captioner: ImageCaptioner, job_id: str) -> Job:
        """Return a job over images or topics or raise 404."""
        job = captioner.jobs.get(job_id)
        if job is None or job.kind not in (CAPTIONS, TAG_PROPOSALS, TOPIC_NAMES):
            raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown job")
        return job

    @router.get("/status")
    async def caption_status(captioner: captioner_dep, model: model_dep) -> CaptionStatusOut:
        """Return whether images can be captioned, with which model and in which language."""
        return CaptionStatusOut(
            available=captioner.available and model,
            offered=model,
            model=captioner.settings.model,
            language=captioner.settings.language,
        )

    @router.post("/jobs", status_code=status.HTTP_202_ACCEPTED)
    async def start(
        body: CaptionRequest, captioner: captioner_dep, prompts: prompts_dep, model: model_dep
    ) -> CaptionJobOut:
        """Caption catalog images in the background (one after another, on the CPU)."""
        startable(captioner, model)
        options = CaptionOptions(
            tuple(dict.fromkeys(body.fields)), body.overwrite, body.use_prompt and prompts
        )
        return job_out(captioner.submit(body.image_ids, options))

    @router.post("/tags", status_code=status.HTTP_202_ACCEPTED)
    async def propose_tags(
        body: TagProposalRequest, captioner: captioner_dep, model: model_dep
    ) -> CaptionJobOut:
        """Let the model choose tags from the catalog's tags; shown as tag suggestions."""
        startable(captioner, model)
        return job_out(captioner.submit_tag_proposals(body.image_ids, body.overwrite))

    @router.post("/topics", status_code=status.HTTP_202_ACCEPTED)
    async def name_topics(
        body: TopicNamesRequest, captioner: captioner_dep, session: session_dep, model: model_dep
    ) -> CaptionJobOut:
        """Let the model suggest names for topics; a topic is named only by a click."""
        startable(captioner, model)
        wanted = body.cluster_ids or await unnamed_clusters(session)
        if not wanted:
            raise HTTPException(status.HTTP_409_CONFLICT, "every topic has a name or suggestions")
        return job_out(captioner.submit_topic_names(wanted))

    @router.get("/topics")
    async def list_topic_jobs(captioner: captioner_dep) -> list[CaptionJobOut]:
        """Return the jobs suggesting topic names, newest first."""
        return [job_out(j) for j in captioner.jobs.list() if j.kind == TOPIC_NAMES]

    @router.post("/prompts", status_code=status.HTTP_202_ACCEPTED)
    async def convert_prompt(
        body: ConversionRequest, captioner: captioner_dep, prompts: prompts_dep, model: model_dep
    ) -> ConversionJobOut:
        """Convert the prompt of an image for other generators; saved as proposals."""
        if not prompts:
            raise HTTPException(
                status.HTTP_403_FORBIDDEN, "the catalog does not offer prompts (catalog type)"
            )
        startable(captioner, model)
        targets = [Target(t) for t in body.targets]
        return conversion_out(captioner.submit_conversion(body.image_id, targets))

    @router.get("/prompts/{job_id}")
    async def get_conversion(job_id: str, captioner: captioner_dep) -> ConversionJobOut:
        """Return the state of a prompt conversion job."""
        job = captioner.jobs.get(job_id)
        if job is None or job.kind != PROMPT_CONVERSIONS:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown job")
        return conversion_out(job)

    @router.get("/jobs")
    async def list_jobs(captioner: captioner_dep) -> list[CaptionJobOut]:
        """Return the captioning jobs, newest first."""
        return [job_out(j) for j in captioner.jobs.list() if j.kind in (CAPTIONS, TAG_PROPOSALS)]

    @router.get("/jobs/{job_id}")
    async def get_job(job_id: str, captioner: captioner_dep) -> CaptionJobOut:
        """Return one captioning job with its progress or result."""
        return job_out(captioning(captioner, job_id))

    @router.post("/jobs/{job_id}/cancel")
    async def cancel_job(job_id: str, captioner: captioner_dep) -> CaptionJobOut:
        """Stop a queued or running job; texts written so far stay."""
        job = captioning(captioner, job_id)
        if not captioner.jobs.cancel(job_id):
            raise HTTPException(status.HTTP_409_CONFLICT, f"job is {job.status.value}")
        return job_out(job)

    return router
