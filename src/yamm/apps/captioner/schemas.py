"""Pydantic schemas of the captioner's API."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from yamm.shared.jobs import JobStatus


class CaptionStatusOut(BaseModel):
    """Whether and how images can be captioned."""

    #: the model can run (the ``clip`` extra is installed) and the catalog type offers it
    available: bool
    #: the catalog type offers the model (``False``: digital art and photo catalogs)
    offered: bool = True
    #: an upscale agent is set up that runs the model on its GPU when it can
    agent: bool = False
    #: longest image side handed to the model in pixels (decides how long an image takes)
    image_size: int
    #: Hugging Face id of the configured model
    model: str
    #: language of the texts (``de`` or ``en``)
    language: str


class CaptionRequest(BaseModel):
    """Catalog images to caption and what to write."""

    image_ids: list[int] = Field(min_length=1, max_length=10_000)
    fields: list[Literal["title", "description"]] = Field(
        default=["title", "description"], min_length=1
    )
    #: replace texts the images have already
    overwrite: bool = False
    #: hand the linked prompt to the model as a hint
    use_prompt: bool = True


class TagProposalRequest(BaseModel):
    """Catalog images to propose tags for."""

    image_ids: list[int] = Field(min_length=1, max_length=10_000)
    #: replace the proposals images have already
    overwrite: bool = True


class TopicNamesRequest(BaseModel):
    """Topics to suggest names for."""

    #: ``None``: all topics called "Thema N" that have no suggestions yet
    cluster_ids: list[int] | None = Field(default=None, min_length=1, max_length=200)


class CaptionProgressOut(BaseModel):
    """Live state of a run."""

    phase: str
    total: int
    processed: int
    written: int
    skipped: int
    failed: int
    eta_seconds: float | None = None
    last_image_id: int | None = None
    last_title: str | None = None


class CaptionResultOut(BaseModel):
    """Outcome of a finished run."""

    images: int
    written: int
    skipped: int
    failed: int


class CaptionJobOut(BaseModel):
    """State of a captioning job."""

    id: str
    status: JobStatus
    #: number of images, fields, overwrite, use_prompt
    params: dict[str, object]
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    error: str | None
    progress: CaptionProgressOut | None = None
    result: CaptionResultOut | None = None
    cancellable: bool = False


class ConversionRequest(BaseModel):
    """Convert the prompt of one catalog image for other generators."""

    image_id: int
    targets: list[Literal["sdxl", "midjourney", "flux"]] = Field(min_length=1, max_length=3)


class ConversionJobOut(BaseModel):
    """State of a prompt conversion job."""

    id: str
    status: JobStatus
    error: str | None
    #: ``queued``, ``loading``, ``converting`` or ``done``
    phase: str
    #: targets saved so far
    saved: list[str]
    targets: list[str]
