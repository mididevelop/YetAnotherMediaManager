"""API schemas of the prompt endpoints."""

from datetime import datetime
from typing import Any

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


class OrphanTrashIn(BaseModel):
    """Which sidecars without image to move into the trash."""

    #: these unlinked prompts only (default: all)
    ids: list[int] | None = Field(default=None, max_length=100_000)
    #: only count, move nothing
    dry_run: bool = False


class OrphanTrashOut(BaseModel):
    """Sidecars without image found or moved into the trash."""

    orphans: int
    moved: int
    #: already gone from disk (their prompts were dropped)
    vanished: int
    failed: dict[str, str]
    #: unlinked prompts kept: image not in the catalog or folder not readable
    kept: int
    trash_dir: str


class SuggestionOut(BaseModel):
    """A prompt converted for another generator, proposed for an image."""

    id: int
    image_id: int
    target: str
    text: str
    negative: str | None
    notes: str | None
    model: str | None
    #: ``path`` (``model``/``mechanical``), ``style``, ``tokens``, ``generator`` (SDXL)
    details: dict[str, Any] | None = None
    created_at: datetime


class SettingStatsOut(BaseModel):
    """The images made with one value of a generator setting."""

    value: str | float
    images: int
    #: rated and not rejected
    rated: int
    mean_rating: float | None
    #: from 4 stars, not rejected
    good: int
    rejected: int


class GeneratorStatsOut(BaseModel):
    """Per generator setting its values, most images first."""

    images: int
    model: list[SettingStatsOut]
    sampler: list[SettingStatsOut]
    steps: list[SettingStatsOut]
    cfg: list[SettingStatsOut]


class PhraseOut(BaseModel):
    """A prompt phrase and how it occurs with good and rejected images."""

    phrase: str
    good: int
    rejected: int
    #: above 0 it leans to the good images (log of the ratio of the shares)
    lean: float


class PhrasesOut(BaseModel):
    """Prompt phrases leaning to good or to rejected images."""

    good: int
    rejected: int
    ready: bool
    #: images each side needs
    needed: int
    favoured: list[PhraseOut]
    avoided: list[PhraseOut]


class ChangeOut(BaseModel):
    """Where a prompt text differs from its family's reference (empty: added/removed)."""

    before: str
    after: str


class FamilyMemberOut(BaseModel):
    """A prompt text of a family."""

    effective_hash: str
    text: str
    images: int
    rated: int
    mean_rating: float | None
    rejected: int
    #: how it differs from the reference (empty for the reference)
    changes: list[ChangeOut]
    sample_image_ids: list[int]


class FamilyOut(BaseModel):
    """Prompt texts differing in a few places; the first member is the reference."""

    images: int
    members: list[FamilyMemberOut]


class FamilyPageOut(BaseModel):
    """A page of the prompt families, the most images first."""

    total: int
    #: prompt texts with images compared
    texts: int
    offset: int
    families: list[FamilyOut]


class PromptFilesIn(BaseModel):
    """Prompt texts whose image files are wanted."""

    hashes: list[str] = Field(min_length=1, max_length=1000)


class PromptFilesOut(BaseModel):
    """The files of the present images of some prompt texts (at most 5000)."""

    paths: list[str]
