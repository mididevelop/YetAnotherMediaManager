# The parameter types (``Annotated[..., Depends(arg)]``) are built from the host's
# dependencies at runtime (``CaptionDeps``), so they are no static type aliases.
# pyright: reportInvalidTypeForm=false
"""Router of the image captioner (``/api/captions``), hosted by the thumbnail viewer."""

from collections.abc import AsyncIterator, Callable

from fastapi import APIRouter, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.captioner.jobs import (
    CAPTIONS,
    TAG_PROPOSALS,
    TOPIC_NAMES,
    ImageCaptioner,
)
from yamm.apps.captioner.routes.common import CaptionDeps, job_out, startable
from yamm.apps.captioner.routes.conversions import add_conversion_routes
from yamm.apps.captioner.routes.topics import add_topic_routes
from yamm.apps.captioner.schemas import (
    CaptionJobOut,
    CaptionRequest,
    CaptionStatusOut,
    TagProposalRequest,
)
from yamm.apps.captioner.service import CaptionOptions
from yamm.shared.jobs import Job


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
    deps = CaptionDeps.of(get_captioner, get_session, prompts_offered, model_offered)
    captioner_dep = deps.captioner
    prompts_dep = deps.prompts
    model_dep = deps.model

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
            agent=captioner.settings.agent is not None,
            image_size=captioner.settings.image_size,
            model=captioner.settings.model,
            language=captioner.settings.language,
        )

    @router.post("/jobs", status_code=status.HTTP_202_ACCEPTED)
    async def start(
        body: CaptionRequest, captioner: captioner_dep, prompts: prompts_dep, model: model_dep
    ) -> CaptionJobOut:
        """Caption catalog images in the background (one after another)."""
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

    add_topic_routes(router, deps)
    add_conversion_routes(router, deps)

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
