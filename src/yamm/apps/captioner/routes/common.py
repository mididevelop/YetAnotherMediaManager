"""Shared parts of the ``/api/captions`` endpoints: dependencies, refusals, job answers."""

from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from typing import Annotated, Any

from fastapi import Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.captioner.jobs import (
    CAPTIONS_MISSING,
    ImageCaptioner,
)
from yamm.apps.captioner.schemas import (
    CaptionJobOut,
    CaptionProgressOut,
    CaptionResultOut,
)
from yamm.shared.jobs import Job

type SessionGetter = Callable[..., AsyncIterator[AsyncSession]]


@dataclass(frozen=True)
class CaptionDeps:
    """``Annotated[..., Depends(...)]`` types of the host's dependencies.

    ``captioner`` is the image captioner, ``session`` a catalog session, ``prompts``
    whether the catalog offers prompts and ``model`` whether it offers the model at all.
    """

    captioner: object
    session: object
    prompts: object
    model: object

    @classmethod
    def of(
        cls,
        get_captioner: Callable[..., ImageCaptioner],
        get_session: SessionGetter,
        prompts_offered: Callable[..., bool],
        model_offered: Callable[..., bool],
    ) -> CaptionDeps:
        """Wrap the host's dependency functions."""
        return cls(
            captioner=Annotated[ImageCaptioner, Depends(get_captioner)],
            session=Annotated[AsyncSession, Depends(get_session, scope="function")],
            prompts=Annotated[bool, Depends(prompts_offered)],
            model=Annotated[bool, Depends(model_offered)],
        )


#: refusal of a new job in a catalog type without the model (``specs/katalogtyp.md``)
MODEL_NOT_OFFERED = "the catalog does not offer the vision-language model (catalog type)"


def startable(captioner: ImageCaptioner, model: bool) -> None:
    """Refuse a new job: 403 for a catalog type without the model, 503 without it."""
    if not model:
        raise HTTPException(status.HTTP_403_FORBIDDEN, MODEL_NOT_OFFERED)
    if not captioner.available:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, CAPTIONS_MISSING)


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
