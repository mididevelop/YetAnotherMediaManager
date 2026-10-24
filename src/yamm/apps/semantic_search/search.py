"""Catalog images nearest to a search text's vector (SQL cosine distance only).

The text is encoded by the caller (:meth:`~yamm.apps.semantic_search.analysis.
SemanticSearch.encode_text`); this module only compares it with the stored image
vectors, so it needs no ML libraries.
"""

from collections.abc import Sequence

from sqlalchemy import Select, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.semantic_search.models import ImageClipEmbedding
from yamm.apps.thumbnail_viewer.models import CatalogImage

#: results of a search by default (nearest first; there is no distance threshold:
#: SigLIP's text-to-image distances differ too much between queries)
DEFAULT_LIMIT = 200


async def nearest_images(
    session: AsyncSession,
    vector: Sequence[float],
    model_name: str,
    candidates: Select | None = None,
    *,
    limit: int = DEFAULT_LIMIT,
) -> list[tuple[CatalogImage, float]]:
    """Return the ``limit`` catalog images nearest to ``vector``, nearest first.

    Only embeddings of ``model_name`` count; ``candidates`` (a select of catalog image
    ids, e.g. the active filter) restricts the images.
    """
    # an HNSW scan returns at most ef_search rows, fewer when the filter drops some;
    # iterative scans go on until enough rows passed the filter (pgvector >= 0.8)
    await session.execute(text(f"SET LOCAL hnsw.ef_search = {min(max(limit, 40), 1000)}"))
    await session.execute(text("SET LOCAL hnsw.iterative_scan = strict_order"))
    distance = ImageClipEmbedding.embedding.cosine_distance(list(vector))
    stmt = (
        select(CatalogImage, distance.label("distance"))
        .join(ImageClipEmbedding, ImageClipEmbedding.image_id == CatalogImage.id)
        .where(ImageClipEmbedding.model_name == model_name)
        .order_by(distance, CatalogImage.id)
        .limit(limit)
    )
    if candidates is not None:
        stmt = stmt.where(CatalogImage.id.in_(candidates))
    return [(image, float(dist)) for image, dist in await session.execute(stmt)]


async def analysed_images(session: AsyncSession, model_name: str) -> int:
    """Return the number of catalog images with an embedding of ``model_name``."""
    count = await session.scalar(
        select(func.count())
        .select_from(ImageClipEmbedding)
        .where(ImageClipEmbedding.model_name == model_name)
    )
    return count or 0
