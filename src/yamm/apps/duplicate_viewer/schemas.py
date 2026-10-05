"""Pydantic request/response models of the duplicate viewer API."""

from datetime import datetime
from typing import Self

from pydantic import BaseModel, Field, model_validator

from yamm.shared.jobs import JobStatus
from yamm.shared.media_api import FileOut


class CatalogScope(BaseModel):
    """Catalog images to scan: a Darktable folder and/or tags (missing files excluded)."""

    folder: str | None = None
    recursive: bool = True
    tags: list[str] = Field(default_factory=list)
    match_all: bool = True


class ScanRequest(BaseModel):
    """Parameters of a scan: a folder below the roots *or* a catalog selection."""

    folder: str | None = None
    catalog: CatalogScope | None = None
    recursive: bool = True
    min_similarity: float = Field(0.95, ge=0.5, le=1.0)

    @model_validator(mode="after")
    def _one_source(self) -> Self:
        if (self.folder is None) == (self.catalog is None):
            raise ValueError("give either 'folder' or 'catalog'")
        return self


class ScanResultOut(BaseModel):
    """Duplicate groups found by a scan; each group is sorted best-to-keep first.

    ``folder`` describes the scanned source; ``encoded`` counts newly computed embeddings
    (catalog scans reuse stored ones).
    """

    folder: str
    image_count: int
    groups: list[list[FileOut]]
    encoded: int | None = None


class JobOut(BaseModel):
    """State of a background job."""

    id: str
    kind: str
    status: JobStatus
    params: dict[str, object]
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    error: str | None
    result: ScanResultOut | None = None


class MatchOut(BaseModel):
    """A stored image similar to the queried one."""

    file: FileOut
    distance: float


class TrashRequest(BaseModel):
    """Files to move into the trash folder."""

    paths: list[str] = Field(min_length=1)


class TrashResultOut(BaseModel):
    """Outcome of a trash request."""

    moved: dict[str, str]
    failed: dict[str, str]


class StatsOut(BaseModel):
    """Database statistics and configured roots."""

    embeddings: int
    roots: list[str]


class CatalogFolderOut(BaseModel):
    """A Darktable folder with its number of present images."""

    folder: str
    images: int


class CatalogTagOut(BaseModel):
    """A catalog tag with its image count (including sub-tags)."""

    path: str
    name: str
    depth: int
    total: int
