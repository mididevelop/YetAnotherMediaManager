"""Pydantic request/response models of the duplicate viewer API."""

from datetime import datetime

from pydantic import BaseModel, Field

from yamm.shared.jobs import JobStatus
from yamm.shared.media import FileInfo


class FileOut(BaseModel):
    """An image file shown in the UI."""

    path: str
    name: str
    size: int
    width: int | None
    height: int | None
    modified: datetime

    @classmethod
    def of(cls, info: FileInfo) -> FileOut:
        """Convert a :class:`FileInfo`."""
        return cls(
            path=str(info.path),
            name=info.path.name,
            size=info.size,
            width=info.width,
            height=info.height,
            modified=info.modified,
        )


class ScanRequest(BaseModel):
    """Parameters of a folder scan."""

    folder: str
    recursive: bool = True
    min_similarity: float = Field(0.95, ge=0.5, le=1.0)


class ScanResultOut(BaseModel):
    """Duplicate groups found by a scan; each group is sorted best-to-keep first."""

    folder: str
    image_count: int
    groups: list[list[FileOut]]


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
