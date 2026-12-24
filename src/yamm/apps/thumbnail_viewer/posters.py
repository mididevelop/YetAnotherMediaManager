"""Poster frames of catalog videos: renewing dim ones, forgetting what was read from them.

A video's thumbnails and its embeddings (the CNN one bound to the file path, the SigLIP
one to the catalog image) are read from its poster frame. When that frame changes, the
thumbnails are dropped (rendered again on the next request or catalog check) and the
embeddings are forgotten, so the next analysis encodes the new frame.
"""

from collections.abc import Collection, Iterable
from pathlib import Path

from PIL import Image
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.duplicate_finder.models import ImageEmbedding
from yamm.apps.semantic_search.models import ImageClipEmbedding
from yamm.apps.thumbnail_viewer.thumbnail_cache import BUCKET, catalog_dir
from yamm.shared.video import DIM_SHARE, dark_share


def cached_poster_is_dim(cache_dir: Path, database: str, image_ids: Iterable[int]) -> bool:
    """Whether a cached thumbnail of these images shows a dim frame (blocking).

    Thumbnails cached before poster frames skipped dim openings show the frame a tenth
    into the video, often black or a title on black.
    """
    for image_id in image_ids:
        folder = catalog_dir(cache_dir, database) / str(image_id // BUCKET)
        for thumb in sorted(folder.glob(f"{image_id}_*.webp")):
            try:
                with Image.open(thumb) as image:
                    return dark_share(image) >= DIM_SHARE
            except OSError:
                continue
    return False


async def forget_poster_embeddings(
    session: AsyncSession, paths: Collection[str], image_ids: Collection[int]
) -> None:
    """Forget the embeddings read from the old poster frames (no commit)."""
    if paths:
        await session.execute(delete(ImageEmbedding).where(ImageEmbedding.file_path.in_(paths)))
    if image_ids:
        await session.execute(
            delete(ImageClipEmbedding).where(ImageClipEmbedding.image_id.in_(image_ids))
        )
