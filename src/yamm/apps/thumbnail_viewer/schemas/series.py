"""Series: making, changing, detecting and the overview of all series."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from yamm.apps.thumbnail_viewer.schemas.images import FilterIn


class SeriesCreate(BaseModel):
    """Images that form a new series (they leave their old series)."""

    image_ids: list[int] = Field(min_length=2, max_length=10_000)
    name: str | None = Field(default=None, max_length=200)


class SeriesFromFolder(BaseModel):
    """A catalog folder whose images become a series (one per sub-folder if recursive)."""

    folder: str = Field(min_length=1, max_length=4096)
    recursive: bool = False


class SeriesChange(BaseModel):
    """New name and/or cover of a series; omitted fields stay."""

    name: str | None = Field(default=None, min_length=1, max_length=200)
    cover_id: int | None = None


class SeriesAdd(BaseModel):
    """Images and whole series to put into a series (they leave their old series)."""

    image_ids: list[int] = Field(default_factory=list, max_length=10_000)
    #: series absorbed completely; they dissolve
    merge_ids: list[int] = Field(default_factory=list, max_length=1000)
    #: put them before this member (default: at the end)
    before_id: int | None = None


class SeriesMove(BaseModel):
    """Members of a series to move before another member (default: to the end)."""

    image_ids: list[int] = Field(min_length=1, max_length=10_000)
    before_id: int | None = None


class SeriesSplit(BaseModel):
    """The member that starts the new series, and its name."""

    first_id: int
    name: str | None = Field(default=None, max_length=200)


class SeriesStacks(BaseModel):
    """Images whose whole series are wanted."""

    image_ids: list[int] = Field(min_length=1, max_length=10_000)
    #: a series' images take the place of its first image, in series order
    in_place: bool = False


class SeriesImagesOut(BaseModel):
    """Image ids."""

    image_ids: list[int]


class SeriesLeave(BaseModel):
    """Images to take out of their series."""

    image_ids: list[int] = Field(min_length=1, max_length=10_000)


class SeriesDetectRequest(BaseModel):
    """Where and how to look for series (the images of ``filter`` not in a series)."""

    filter: FilterIn = Field(default_factory=FilterIn)
    #: most seconds between two shots of a burst
    camera_gap: float = Field(default=2.0, gt=0, le=3600)
    #: most seconds between two generated images of a batch or variation
    ai_gap: float = Field(default=300.0, gt=0, le=86_400)
    #: limit AI series by ``ai_gap``; off: any time apart
    check_ai_gap: bool = True
    #: split bursts where the picture changes (stored embeddings, cosine distance)
    check_look: bool = True
    max_distance: float = Field(default=0.1, gt=0, le=1)
    #: fewest images of a proposed series
    min_images: int = Field(default=3, ge=2, le=10_000)


class SeriesProposalIn(BaseModel):
    """A proposed series, in series order."""

    kind: Literal["camera", "ai_batch", "ai_variation", "similar"]
    name: str = Field(min_length=1, max_length=200)
    image_ids: list[int] = Field(min_length=2, max_length=10_000)
    cover_id: int


class SeriesDetectionOut(BaseModel):
    """Series proposed by a detection; nothing is changed yet."""

    #: images looked at (those of the filter that are in no series)
    images: int
    #: all proposals found; ``proposals`` lists at most the first 2000
    total: int
    proposals: list[SeriesProposalIn]


class SeriesApply(BaseModel):
    """Proposals to turn into series."""

    proposals: list[SeriesProposalIn] = Field(min_length=1, max_length=5000)


class SeriesCountOut(BaseModel):
    """How many series or images a change affected."""

    count: int


class SeriesSummaryOut(BaseModel):
    """A series of the overview with its time span."""

    id: int
    name: str
    kind: str
    size: int
    cover_id: int | None
    first_taken: datetime | None
    last_taken: datetime | None
    #: number of different folders its images lie in
    folders: int
    #: peculiarities: pair, folders, cover, gaps
    issues: list[str] = Field(default_factory=list)


class SeriesListOut(BaseModel):
    """A page of the series overview."""

    #: all series that match the search
    total: int
    items: list[SeriesSummaryOut]


class SeriesMerge(BaseModel):
    """Series to absorb into the target series (name and cover of the target stay)."""

    target_id: int
    series_ids: list[int] = Field(min_length=1, max_length=1000)


class SeriesDissolveMany(BaseModel):
    """Series to dissolve; their images stay."""

    series_ids: list[int] = Field(min_length=1, max_length=1000)


class SeriesIssuesOut(BaseModel):
    """How many series show each peculiarity."""

    pair: int
    folders: int
    cover: int
    gaps: int


class SeriesRepair(BaseModel):
    """Series to repair (renumber, new cover); omitted: all that need it."""

    series_ids: list[int] | None = Field(default=None, max_length=1000)
