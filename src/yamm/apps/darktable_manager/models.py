"""Immutable records read from the Darktable databases."""

from dataclasses import dataclass, field
from datetime import datetime
from enum import IntEnum
from pathlib import Path

from yamm.shared.geo import GeoPoint


class ColorLabel(IntEnum):
    """Darktable color labels (``color_labels.color``)."""

    RED = 0
    YELLOW = 1
    GREEN = 2
    BLUE = 3
    PURPLE = 4


@dataclass(frozen=True, slots=True)
class FilmRoll:
    """A Darktable film roll, i.e. an imported folder."""

    id: int
    folder: str
    local_folder: Path


@dataclass(frozen=True, slots=True)
class DtImage:
    """Metadata of one image (one Darktable version of a file)."""

    id: int
    film_id: int
    filename: str
    version: int
    source_path: str
    local_path: Path
    width: int | None
    height: int | None
    taken_at: datetime | None
    imported_at: datetime | None
    changed_at: datetime | None
    rating: int
    rejected: bool
    color_labels: tuple[ColorLabel, ...]
    camera: CameraData = field(default_factory=lambda: CameraData())
    texts: TextMetadata = field(default_factory=lambda: TextMetadata())
    #: id of the leader of the Darktable group the image is in (``None``: leader or alone)
    group_id: int | None = None
    #: where it was taken (Darktable's geotag; ``None``: none)
    location: GeoPoint | None = None


@dataclass(frozen=True, slots=True)
class CameraData:
    """Camera and exposure of a photo (``None`` when unknown)."""

    maker: str | None = None
    model: str | None = None
    lens: str | None = None
    #: seconds, e.g. ``0.004`` for 1/250 s
    exposure_time: float | None = None
    #: f-number
    aperture: float | None = None
    iso: int | None = None
    #: millimetres
    focal_length: float | None = None


@dataclass(frozen=True, slots=True)
class TextMetadata:
    """Descriptive metadata of an image (Darktable's metadata editor fields)."""

    title: str | None = None
    description: str | None = None
    creator: str | None = None
    publisher: str | None = None
    rights: str | None = None
    notes: str | None = None


@dataclass(frozen=True, slots=True)
class DtTag:
    """A tag; ``path`` is the full hierarchical name (``parent|child``).

    ``id`` is ``None`` for parent levels that Darktable does not store as own tags
    (e.g. ``bikini`` when only ``bikini|black`` exists).
    """

    id: int | None
    path: str
    synonyms: tuple[str, ...] = ()

    @property
    def parts(self) -> tuple[str, ...]:
        """Return the hierarchy levels."""
        return tuple(self.path.split("|"))

    @property
    def name(self) -> str:
        """Return the leaf name."""
        return self.parts[-1]

    @property
    def parent_path(self) -> str | None:
        """Return the parent's path, or ``None`` for top-level tags."""
        return "|".join(self.parts[:-1]) or None

    @property
    def depth(self) -> int:
        """Return the nesting level (0 = top level)."""
        return len(self.parts) - 1


@dataclass(frozen=True, slots=True)
class ImageTag:
    """Assignment of a tag to an image (``tagged_images``)."""

    image_id: int
    tag_id: int
