"""Pydantic request/response models of the duplicate finder API."""

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field

from yamm.apps.thumbnail_viewer.catalog import ImageFilter
from yamm.apps.thumbnail_viewer.filters import describe_filter, to_filter
from yamm.apps.thumbnail_viewer.schemas import FilterIn
from yamm.shared.jobs import JobStatus
from yamm.shared.media import FileInfo
from yamm.shared.media_api import FileOut


class ScanMatch(StrEnum):
    """What makes images duplicates in a scan."""

    #: the image content (CNN embeddings, ``min_similarity``)
    CONTENT = "content"
    #: the same file name (ignoring case), in different folders
    NAME = "name"
    #: the same file name without extension (``a.jpg`` and ``a.png``)
    STEM = "stem"


#: how the scope description names the comparison by name
MATCH_LABELS = {ScanMatch.NAME: "gleicher Dateiname", ScanMatch.STEM: "gleicher Name ohne Endung"}


class ScanRequest(BaseModel):
    """Catalog images to scan: the catalog filter of the UI (missing files excluded).

    Without ``filter`` the older fields select a catalog folder and/or tags (rejected
    images included), as stored in jobs of earlier versions.
    """

    filter: FilterIn | None = None
    folder: str | None = None
    recursive: bool = True
    tags: list[str] = Field(default_factory=list)
    match_all: bool = True
    min_similarity: float = Field(default=0.95, ge=0.5, le=1.0)
    match: ScanMatch = ScanMatch.CONTENT

    def to_filter(self) -> ImageFilter:
        """Return the catalog filter selecting the images."""
        if self.filter is not None:
            return to_filter(self.filter)
        return ImageFilter(
            tags=tuple(self.tags),
            match_all=self.match_all,
            folder=self.folder,
            recursive=self.recursive,
            include_rejected=True,
        )

    def describe(self) -> str:
        """Describe the scanned images, e.g. ``Katalog: /pics · Tags: a + b · ★ ≥ 3``.

        A comparison by name is named at the end (``· gleicher Dateiname``).
        """
        if self.filter is not None:
            parts = [describe_filter(self.filter)]
        else:
            parts = [f"Katalog: {self.folder or 'alle Ordner'}"]
            if self.tags:
                parts.append(f"Tags: {(' + ' if self.match_all else ' | ').join(self.tags)}")
        if self.match in MATCH_LABELS:
            parts.append(MATCH_LABELS[self.match])
        return " · ".join(parts)


class DuplicateFileOut(FileOut):
    """A file of a duplicate group with its catalog image."""

    image_id: int

    @classmethod
    def of_image(cls, info: FileInfo, image_id: int) -> DuplicateFileOut:
        """Convert a :class:`FileInfo` of catalog image ``image_id``."""
        return cls(**FileOut.of(info).model_dump(), image_id=image_id)


class ScanResultOut(BaseModel):
    """Duplicate groups found by a scan; each group is sorted best-to-keep first.

    ``scope`` describes the scanned images; ``encoded`` counts newly computed embeddings
    (stored ones are reused).
    """

    scope: str
    image_count: int
    groups: list[list[DuplicateFileOut]]
    encoded: int
    match: ScanMatch = ScanMatch.CONTENT
    #: pairs left out because their images are variants of each other (spec: varianten)
    variant_pairs: int = 0


class AnalysisResultOut(BaseModel):
    """Outcome of an analysis job: catalog images looked at, reused and newly encoded."""

    images: int
    reused: int
    encoded: int
    unreadable: int


class ScanProgressOut(BaseModel):
    """Live state of a scan (see :class:`~yamm.apps.duplicate_finder.service.ScanProgress`)."""

    phase: str = "queued"
    total: int = 0
    reused: int = 0
    to_encode: int = 0
    encoded: int = 0
    unreadable: int = 0
    eta_seconds: float | None = None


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
    progress: ScanProgressOut | None = None
    #: a scan's groups or an analysis' counts (see ``kind``)
    result: ScanResultOut | AnalysisResultOut | None = None
    #: what a scan compares, e.g. ``Katalog: /pics · ★ ≥ 3`` (``None`` for analyses)
    scope: str | None = None
    #: a queued or running scan that can still be cancelled
    cancellable: bool = False


class MatchOut(BaseModel):
    """A stored image similar to the queried one."""

    file: FileOut
    distance: float


class StatsOut(BaseModel):
    """Database statistics."""

    embeddings: int
    #: catalog images (files not flagged missing) without a stored embedding
    unanalysed: int = 0
    #: images can be analysed (the ``ml`` extra is installed)
    available: bool = True


class VariantsIn(BaseModel):
    """Catalog images to make one variant group or to take out of their groups."""

    image_ids: list[int] = Field(min_length=1, max_length=100_000)


class VariantGroupOut(BaseModel):
    """A variant group after marking: its number and how many images it holds."""

    group_id: int
    images: int


class VariantsRemovedOut(BaseModel):
    """How many of the images were in a variant group."""

    removed: int
