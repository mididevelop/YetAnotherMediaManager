"""API schemas of the prompt endpoints."""

from datetime import datetime

from pydantic import BaseModel, Field


class PromptParams(BaseModel):
    """Generation parameters of a prompt."""

    model: str | None
    sampler: str | None
    seed: int | None
    steps: int | None
    cfg_scale: float | None
    width: int | None
    height: int | None
    generated_at: datetime | None


class PromptGroupOut(PromptParams):
    """A prompt text with the numbers of its sidecars and images (list entry)."""

    #: the oldest prompt of the group (its parameters are shown)
    id: int
    effective_hash: str
    effective: str
    negative: str | None
    files: int
    images: int
    favorite: bool
    sample_image_ids: list[int] = Field(default_factory=list)


class PromptPageOut(BaseModel):
    """One page of prompt groups."""

    total: int
    offset: int
    items: list[PromptGroupOut]


class PromptOut(PromptParams):
    """One prompt with all its parts."""

    id: int
    effective_hash: str
    effective: str
    core: str
    starter: str | None
    ending: str | None
    negative: str | None
    source_path: str
    format: str
    favorite: bool
    #: sidecars and images sharing the effective text
    files: int
    images: int


class FavoriteOut(BaseModel):
    """Favorite state of a prompt text."""

    effective_hash: str
    favorite: bool


class PromptStatsOut(BaseModel):
    """Numbers of the prompt catalog."""

    files: int
    texts: int
    images: int
    #: sidecars no catalog image is linked to
    unlinked: int = 0


class UnlinkedPromptOut(BaseModel):
    """A sidecar without catalog image and why."""

    id: int
    source_path: str
    key: str
    #: ``not_in_catalog``, ``no_image`` or ``folder_missing``
    reason: str
    #: the image file found next to it (``not_in_catalog``)
    image: str | None = None


class UnlinkedPageOut(BaseModel):
    """One page of prompts without image."""

    total: int
    offset: int
    items: list[UnlinkedPromptOut]
