"""Catalog images nearest to a search vector (SQL cosine distance only).

The vector is a search text's (encoded by the caller, :meth:`~yamm.apps.semantic_search.
analysis.SemanticSearch.encode_text`) or a catalog image's stored one; this module only
compares it with the stored image vectors, so it needs no ML libraries.
"""

from collections.abc import Sequence

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.semantic_search.models import ImageClipEmbedding
from yamm.apps.thumbnail_viewer.models import DAMAGE_UNREADABLE, CatalogImage
from yamm.shared.database import AnySelect

#: results of a search by default (nearest first; there is no distance threshold:
#: SigLIP's text-to-image distances differ too much between queries)
DEFAULT_LIMIT = 200
#: rows an iterative index scan may visit (pgvector's default of 20 000 would end deep
#: pages of a big catalog early)
_MAX_SCAN_TUPLES = 1_000_000


async def prepare_scan(session: AsyncSession, rows: int) -> None:
    """Let the index scans of this transaction return ``rows`` nearest images per vector.

    An HNSW scan returns at most ``ef_search`` rows, fewer when a filter drops some;
    iterative scans go on until enough rows passed the filter (pgvector >= 0.8).
    """
    ef_search = min(max(rows, 40), 1000)
    await session.execute(text(f"SET LOCAL hnsw.ef_search = {ef_search}"))
    await session.execute(text("SET LOCAL hnsw.iterative_scan = strict_order"))
    await session.execute(text(f"SET LOCAL hnsw.max_scan_tuples = {_MAX_SCAN_TUPLES}"))


async def nearest_images(
    session: AsyncSession,
    vector: Sequence[float],
    model_name: str,
    candidates: AnySelect | None = None,
    *,
    limit: int = DEFAULT_LIMIT,
    offset: int = 0,
) -> list[tuple[CatalogImage, float]]:
    """Return the catalog images nearest to ``vector``, nearest first (one page).

    Only embeddings of ``model_name`` count; ``candidates`` (a select of catalog image
    ids, e.g. the active filter) restricts the images.
    """
    await prepare_scan(session, limit + offset)
    distance = ImageClipEmbedding.embedding.cosine_distance(list(vector))
    stmt = (
        select(CatalogImage, distance.label("distance"))
        .join(ImageClipEmbedding, ImageClipEmbedding.image_id == CatalogImage.id)
        .where(ImageClipEmbedding.model_name == model_name)
        .order_by(distance, CatalogImage.id)
        .limit(limit)
        .offset(offset)
    )
    if candidates is not None:
        stmt = stmt.where(CatalogImage.id.in_(candidates))
    return [(image, float(dist)) for image, dist in await session.execute(stmt)]


async def image_vector(session: AsyncSession, image_id: int, model_name: str) -> list[float] | None:
    """Return the stored vector of catalog image ``image_id`` (``None``: not analysed)."""
    vector = await session.scalar(
        select(ImageClipEmbedding.embedding).where(
            ImageClipEmbedding.image_id == image_id,
            ImageClipEmbedding.model_name == model_name,
        )
    )
    return None if vector is None else list(vector)


async def analysed_images(
    session: AsyncSession, model_name: str, candidates: AnySelect | None = None
) -> int:
    """Return the number of catalog images with an embedding of ``model_name``.

    ``candidates`` (a select of catalog image ids) counts only those images.
    """
    stmt = (
        select(func.count())
        .select_from(ImageClipEmbedding)
        .where(ImageClipEmbedding.model_name == model_name)
    )
    if candidates is not None:
        stmt = stmt.where(ImageClipEmbedding.image_id.in_(candidates))
    return await session.scalar(stmt) or 0


async def unanalysed_images(session: AsyncSession, model_name: str) -> int:
    """Return the number of catalog images an analysis would encode (no current vector).

    Images whose file is missing or unreadable are left out, as are changed files
    with an older vector (only the analysis compares the file times).
    """
    analysed = (
        select(ImageClipEmbedding.image_id)
        .where(
            ImageClipEmbedding.image_id == CatalogImage.id,
            ImageClipEmbedding.model_name == model_name,
        )
        .exists()
    )
    count = await session.scalar(
        select(func.count())
        .select_from(CatalogImage)
        .where(
            CatalogImage.missing.is_(False),
            CatalogImage.file_damage.is_distinct_from(DAMAGE_UNREADABLE),
            ~analysed,
        )
    )
    return count or 0
