"""Images of a series that do not fit it, from their SigLIP vectors.

The series' centre is the mean of its (unit) vectors; an image is an outlier when its
cosine distance from the centre is clearly larger than the series' usual one (a robust
z-score from the median and the median absolute deviation, :data:`MIN_Z`) and also large
in itself (:data:`MIN_DISTANCE`), so a tight series does not flag harmless differences.
Series need :data:`MIN_IMAGES` analysed images; nothing is changed.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.semantic_search.models import ImageClipEmbedding
from yamm.apps.thumbnail_viewer.models import CatalogImage

if TYPE_CHECKING:
    import numpy as np

#: analysed images a series needs for the comparison
MIN_IMAGES = 4
#: robust z-score from which an image is an outlier
MIN_Z = 3.0
#: cosine distance from the centre an outlier has at least
MIN_DISTANCE = 0.15


@dataclass(frozen=True, slots=True)
class Outlier:
    """An image far from the centre of its series."""

    image_id: int
    path: str
    #: cosine distance from the centre of the series
    distance: float


@dataclass(frozen=True, slots=True)
class SeriesOutliers:
    """Outliers of one series."""

    #: images of the series with a vector
    analysed: int
    #: images of the series
    images: int
    #: most distant first
    outliers: list[Outlier]


def distances(vectors: np.ndarray) -> np.ndarray:
    """Return each vector's cosine distance from the mean direction of all."""
    import numpy as np

    unit = vectors / np.maximum(np.linalg.norm(vectors, axis=1, keepdims=True), 1e-12)
    centre = unit.mean(axis=0)
    centre /= max(float(np.linalg.norm(centre)), 1e-12)
    return 1.0 - unit @ centre


def outlier_mask(distance: np.ndarray) -> np.ndarray:
    """Return which distances are outliers (see the module)."""
    import numpy as np

    median = float(np.median(distance))
    spread = 1.4826 * float(np.median(np.abs(distance - median))) + 1e-6
    return ((distance - median) / spread >= MIN_Z) & (distance >= MIN_DISTANCE)


async def series_outliers(session: AsyncSession, series_id: int, model_name: str) -> SeriesOutliers:
    """Return the images of series ``series_id`` that do not fit it."""
    import numpy as np

    images = await session.scalar(select(func.count()).where(CatalogImage.series_id == series_id))
    rows = (
        await session.execute(
            select(CatalogImage.id, CatalogImage.path, ImageClipEmbedding.embedding)
            .join(ImageClipEmbedding, ImageClipEmbedding.image_id == CatalogImage.id)
            .where(CatalogImage.series_id == series_id, ImageClipEmbedding.model_name == model_name)
            .order_by(CatalogImage.series_pos)
        )
    ).all()
    if len(rows) < MIN_IMAGES:
        return SeriesOutliers(len(rows), images or 0, [])
    distance = distances(np.asarray([list(r[2]) for r in rows], dtype=np.float64))
    found = [
        Outlier(row[0], row[1], float(d))
        for row, d, is_outlier in zip(rows, distance, outlier_mask(distance), strict=True)
        if is_outlier
    ]
    found.sort(key=lambda o: -o.distance)
    return SeriesOutliers(len(rows), images or 0, found)
