"""Visually similar catalog images from the stored embeddings (SQL cosine distance only).

Reads ``image_embeddings`` written by the duplicate scans; it never computes
embeddings itself, so apps using it (the thumbnail viewer) need no ML libraries.
"""

from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.duplicate_finder.models import ImageEmbedding
from yamm.apps.thumbnail_viewer.models import CatalogImage
from yamm.shared.vector_search import prepare_scan

#: default cosine distance for "similar" (looser than the duplicate threshold of 0.05)
DEFAULT_SIMILAR_DISTANCE = 0.15


@dataclass(frozen=True, slots=True)
class SimilarImages:
    """Catalog images near a source image, nearest first.

    ``indexed`` is false when the source has no stored embedding yet (not scanned).
    """

    source: CatalogImage
    indexed: bool
    matches: list[tuple[CatalogImage, float]] = field(default_factory=list)


async def similar_catalog_images(
    session: AsyncSession,
    image_id: int,
    *,
    max_distance: float = DEFAULT_SIMILAR_DISTANCE,
    limit: int = 100,
    rejected: bool = False,
    rejected_only: bool = False,
) -> SimilarImages | None:
    """Return the catalog images within ``max_distance`` of image ``image_id``.

    Only embeddings of the source's model are compared; other versions of the source
    file and missing files are left out. Rejected images are left out unless
    ``rejected`` is set; ``rejected_only`` keeps nothing but them (like the catalog
    filter). ``None`` if the image is unknown.
    """
    source = await session.get(CatalogImage, image_id)
    if source is None:
        return None
    found = (
        await session.execute(
            select(ImageEmbedding.embedding, ImageEmbedding.model_name).where(
                ImageEmbedding.file_path == source.path
            )
        )
    ).first()
    if found is None:
        return SimilarImages(source=source, indexed=False)
    embedding, model_name = found
    await prepare_scan(session, limit * 2)
    distance = ImageEmbedding.embedding.cosine_distance(embedding)
    # nearest embeddings first (index-friendly), then the catalog rows of those files
    nearest = (
        select(ImageEmbedding.file_path, distance.label("distance"))
        .where(
            ImageEmbedding.model_name == model_name,
            ImageEmbedding.file_path != source.path,
            distance <= max_distance,
        )
        .order_by(distance)
        .limit(limit * 2)
        .subquery()
    )
    query = (
        select(CatalogImage, nearest.c.distance)
        .join(nearest, nearest.c.file_path == CatalogImage.path)
        .where(CatalogImage.missing.is_(False))
    )
    if rejected_only:
        query = query.where(CatalogImage.rejected.is_(True))
    elif not rejected:
        query = query.where(CatalogImage.rejected.is_(False))
    rows = await session.execute(query.order_by(nearest.c.distance, CatalogImage.id).limit(limit))
    return SimilarImages(
        source=source,
        indexed=True,
        matches=[(image, float(dist)) for image, dist in rows],
    )
