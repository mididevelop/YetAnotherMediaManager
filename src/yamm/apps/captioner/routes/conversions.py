# The parameter types (``Annotated[..., Depends(arg)]``) are built from the host's
# dependencies at runtime (``CaptionDeps``), so they are no static type aliases.
# pyright: reportInvalidTypeForm=false
"""Prompts converted for other generators by the model (``/api/captions/prompts``)."""

from fastapi import APIRouter, HTTPException, status

from yamm.apps.captioner.jobs import PROMPT_CONVERSIONS
from yamm.apps.captioner.routes.common import CaptionDeps, startable
from yamm.apps.captioner.schemas import (
    ConversionJobOut,
    ConversionRequest,
)
from yamm.apps.prompt_manager.convert import Target
from yamm.shared.jobs import Job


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


def add_conversion_routes(router: APIRouter, deps: CaptionDeps) -> None:
    """Add the routes starting and reading prompt conversions."""
    captioner_dep = deps.captioner
    prompts_dep = deps.prompts
    model_dep = deps.model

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
