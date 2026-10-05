"""Service layer: store embeddings, query duplicates in SQL, batch-scan folders.

Database functions take an :class:`AsyncSession`; the caller owns the transaction
(e.g. :func:`yamm.shared.database.session_scope`). The CNN is injected, so this module
does not import torch unless :func:`scan_folder` / :func:`index_folder` are used.
"""

import asyncio
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.duplicate_viewer.models import ImageEmbedding

if TYPE_CHECKING:
    from imagededup.methods import CNN

DEFAULT_MAX_DISTANCE = 0.1  # cosine distance; equals imagededup similarity 0.9
_UPSERT_CHUNK = 1000


@dataclass(frozen=True, slots=True)
class Match:
    """A duplicate candidate and its cosine distance (0 = identical)."""

    file_path: Path
    distance: float


# --- Method A: store / update ------------------------------------------------------------


async def upsert_embeddings(
    session: AsyncSession, embeddings: Mapping[Path, Sequence[float]], model_name: str
) -> int:
    """Insert or update embeddings keyed by file path; return the number of rows written."""
    rows = [
        {"file_path": str(path), "embedding": list(vec), "model_name": model_name}
        for path, vec in embeddings.items()
    ]
    for start in range(0, len(rows), _UPSERT_CHUNK):
        stmt = insert(ImageEmbedding).values(rows[start : start + _UPSERT_CHUNK])
        stmt = stmt.on_conflict_do_update(
            index_elements=[ImageEmbedding.file_path],
            set_={
                "embedding": stmt.excluded.embedding,
                "model_name": stmt.excluded.model_name,
                "updated_at": func.now(),
            },
        )
        await session.execute(stmt)
    return len(rows)


async def upsert_embedding(
    session: AsyncSession, file_path: Path, embedding: Sequence[float], model_name: str
) -> None:
    """Insert or update the embedding of a single file."""
    await upsert_embeddings(session, {file_path: embedding}, model_name)


async def delete_embeddings(session: AsyncSession, file_paths: Iterable[Path]) -> None:
    """Remove embeddings, e.g. for files deleted from disk."""
    paths = [str(p) for p in file_paths]
    rows = await session.scalars(select(ImageEmbedding).where(ImageEmbedding.file_path.in_(paths)))
    for row in rows:
        await session.delete(row)


# --- Method B: SQL-level cosine distance -------------------------------------------------


async def find_similar(
    session: AsyncSession,
    embedding: Sequence[float],
    *,
    max_distance: float = DEFAULT_MAX_DISTANCE,
    limit: int = 20,
    exclude: Path | None = None,
) -> list[Match]:
    """Return stored images within ``max_distance`` of ``embedding``, nearest first."""
    distance = ImageEmbedding.embedding.cosine_distance(embedding)
    stmt = (
        select(ImageEmbedding.file_path, distance.label("distance"))
        .where(distance <= max_distance)
        .order_by(distance)
        .limit(limit)
    )
    if exclude is not None:
        stmt = stmt.where(ImageEmbedding.file_path != str(exclude))
    rows = await session.execute(stmt)
    return [Match(Path(path), float(dist)) for path, dist in rows]


async def find_duplicates_of(
    session: AsyncSession,
    file_path: Path,
    *,
    max_distance: float = DEFAULT_MAX_DISTANCE,
    limit: int = 20,
) -> list[Match]:
    """Find duplicates of an already indexed file; raise ``KeyError`` if it is unknown."""
    embedding = await session.scalar(
        select(ImageEmbedding.embedding).where(ImageEmbedding.file_path == str(file_path))
    )
    if embedding is None:
        raise KeyError(f"no embedding stored for {file_path}")
    return await find_similar(
        session, embedding, max_distance=max_distance, limit=limit, exclude=file_path
    )


# --- Method C: batch folder scan ---------------------------------------------------------


def scan_folder(
    cnn: CNN,
    folder: Path,
    *,
    min_similarity: float = 1 - DEFAULT_MAX_DISTANCE,
    recursive: bool = True,
) -> dict[Path, list[Match]]:
    """Run ``cnn.find_duplicates()`` over ``folder``; only files with matches are returned.

    CPU-bound and blocking: call it via ``run_in_threadpool`` from async code.
    """
    root = folder.absolute()
    result = cnn.find_duplicates(
        image_dir=root, min_similarity_threshold=min_similarity, scores=True, recursive=recursive
    )
    return {
        root / name: [Match(root / dup, 1 - float(score)) for dup, score in dups]
        for name, dups in result.items()
        if dups
    }


async def index_folder(
    session: AsyncSession, cnn: CNN, folder: Path, *, recursive: bool = True
) -> int:
    """Encode every image in ``folder`` and upsert the embeddings (A + extractor)."""
    from yamm.apps.duplicate_viewer.features import MODEL_NAME, encode_folder

    embeddings = await asyncio.to_thread(encode_folder, cnn, folder, recursive=recursive)
    return await upsert_embeddings(session, embeddings, MODEL_NAME)
