"""Pydantic response models of the thumbnail viewer catalog API."""

from datetime import datetime

from pydantic import BaseModel

from yamm.shared.jobs import JobStatus


class CatalogImageOut(BaseModel):
    """An image from the Darktable catalog."""

    id: int
    path: str
    filename: str
    folder: str
    width: int | None
    height: int | None
    taken_at: datetime | None
    rating: int
    rejected: bool
    color_labels: list[int]
    tags: list[str]


class ImagePageOut(BaseModel):
    """One page of search results."""

    total: int
    offset: int
    images: list[CatalogImageOut]


class TagOut(BaseModel):
    """A tag with direct and hierarchical (incl. sub-tags) image counts."""

    id: int
    path: str
    name: str
    depth: int
    parent_id: int | None
    direct: int
    total: int


class FolderOut(BaseModel):
    """A Darktable folder with its image count."""

    folder: str
    images: int


class CatalogStatsOut(BaseModel):
    """Catalog size, last sync and the running sync job (if any)."""

    images: int
    tags: int
    last_synced: datetime | None
    darktable_library: str


class SyncJobOut(BaseModel):
    """State of a Darktable sync job."""

    id: str
    status: JobStatus
    error: str | None
    created_at: datetime
    finished_at: datetime | None
    result: dict[str, float | int] | None
