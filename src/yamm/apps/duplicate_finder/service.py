"""Service layer: store embeddings, query duplicates in SQL, batch-scan folders.

Database functions take an :class:`AsyncSession`; the caller owns the transaction
(e.g. :func:`yamm.shared.database.session_scope`). The CNN is injected, so this module
does not import torch unless the folder functions (method C) are used.
"""

import asyncio
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.duplicate_finder.models import ImageEmbedding
from yamm.shared.logging import get_logger

if TYPE_CHECKING:
    from imagededup.methods import CNN

log = get_logger(__name__)

DEFAULT_MAX_DISTANCE = 0.05  # cosine distance; equals imagededup similarity 0.95
_UPSERT_CHUNK = 1000


@dataclass(frozen=True, slots=True)
class Match:
    """A duplicate candidate and its cosine distance (0 = identical)."""

    file_path: Path
    distance: float


type ScanResult = dict[Path, list[Match]]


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
    model_name: str | None = None,
) -> list[Match]:
    """Return stored images within ``max_distance`` of ``embedding``, nearest first.

    Pass ``model_name`` to ignore embeddings computed by a different extractor.
    """
    distance = ImageEmbedding.embedding.cosine_distance(embedding)
    stmt = (
        select(ImageEmbedding.file_path, distance.label("distance"))
        .where(distance <= max_distance)
        .order_by(distance)
        .limit(limit)
    )
    if exclude is not None:
        stmt = stmt.where(ImageEmbedding.file_path != str(exclude))
    if model_name is not None:
        stmt = stmt.where(ImageEmbedding.model_name == model_name)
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
    row = await session.execute(
        select(ImageEmbedding.embedding, ImageEmbedding.model_name).where(
            ImageEmbedding.file_path == str(file_path)
        )
    )
    if (found := row.first()) is None:
        raise KeyError(f"no embedding stored for {file_path}")
    embedding, model_name = found
    return await find_similar(
        session,
        embedding,
        max_distance=max_distance,
        limit=limit,
        exclude=file_path,
        model_name=model_name,
    )


# --- Method C: batch folder scan ---------------------------------------------------------


def _to_matches(root: Path, result: Mapping[str, Sequence[tuple[str, float]]]) -> ScanResult:
    """Convert ``find_duplicates(scores=True)`` output into absolute paths and distances."""
    return {
        root / name: [Match(root / dup, 1 - float(score)) for dup, score in dups]
        for name, dups in result.items()
        if dups
    }


def scan_folder(
    cnn: CNN,
    folder: Path,
    *,
    min_similarity: float = 1 - DEFAULT_MAX_DISTANCE,
    recursive: bool = True,
    sim_workers: int = 1,
) -> ScanResult:
    """Run ``cnn.find_duplicates()`` over ``folder``; only files with matches are returned.

    CPU-bound and blocking: call it via ``asyncio.to_thread`` from async code. Keep
    ``sim_workers=1`` inside a threaded server, as imagededup forks worker processes.
    """
    root = folder.absolute()
    result = cnn.find_duplicates(
        image_dir=root,
        min_similarity_threshold=min_similarity,
        scores=True,
        recursive=recursive,
        num_sim_workers=sim_workers,
    )
    return _to_matches(root, result)


def group_duplicates(result: ScanResult) -> list[list[Path]]:
    """Merge pairwise matches into groups (connected components), largest group first."""
    parent: dict[Path, Path] = {}

    def find(path: Path) -> Path:
        parent.setdefault(path, path)
        while parent[path] != path:
            parent[path] = parent[parent[path]]
            path = parent[path]
        return path

    for path, matches in result.items():
        for match in matches:
            parent[find(match.file_path)] = find(path)

    groups: dict[Path, list[Path]] = {}
    for path in parent:
        groups.setdefault(find(path), []).append(path)
    return sorted((sorted(g) for g in groups.values()), key=lambda g: (-len(g), g[0]))


async def index_folder(
    session: AsyncSession, cnn: CNN, folder: Path, *, recursive: bool = True
) -> int:
    """Encode every image in ``folder`` and upsert the embeddings (A + extractor)."""
    from yamm.apps.duplicate_finder.features import MODEL_NAME, encode_folder

    embeddings = await asyncio.to_thread(encode_folder, cnn, folder, recursive=recursive)
    return await upsert_embeddings(session, embeddings, MODEL_NAME)


async def scan_and_index(
    session: AsyncSession,
    cnn: CNN,
    folder: Path,
    *,
    min_similarity: float = 1 - DEFAULT_MAX_DISTANCE,
    recursive: bool = True,
) -> tuple[int, ScanResult]:
    """Encode ``folder`` once, store the embeddings (A) and batch-scan them (C).

    Returns the number of encoded images and the duplicate matches.
    """
    from yamm.apps.duplicate_finder.features import MODEL_NAME, to_vector

    root = folder.absolute()
    encodings = await asyncio.to_thread(cnn.encode_images, image_dir=root, recursive=recursive)
    if not encodings:
        return 0, {}
    await upsert_embeddings(
        session, {root / name: to_vector(vec) for name, vec in encodings.items()}, MODEL_NAME
    )
    result = await asyncio.to_thread(
        cnn.find_duplicates,
        encoding_map=encodings,
        min_similarity_threshold=min_similarity,
        scores=True,
        num_sim_workers=1,
    )
    return len(encodings), _to_matches(root, result)


# --- Method C on a file list (e.g. catalog filter): reuse stored embeddings ---------------

_LOOKUP_CHUNK = 5000


async def stored_embeddings(
    session: AsyncSession, files: Sequence[Path], model_name: str
) -> dict[Path, tuple[list[float], datetime]]:
    """Return the stored embeddings (and their time) of ``files`` for ``model_name``."""
    found: dict[Path, tuple[list[float], datetime]] = {}
    keys = [str(f) for f in files]
    for start in range(0, len(keys), _LOOKUP_CHUNK):
        rows = await session.execute(
            select(ImageEmbedding.file_path, ImageEmbedding.embedding, ImageEmbedding.updated_at)
            .where(ImageEmbedding.file_path.in_(keys[start : start + _LOOKUP_CHUNK]))
            .where(ImageEmbedding.model_name == model_name)
        )
        found.update({Path(path): (list(vec), updated) for path, vec, updated in rows})
    return found


def _outdated(files: Sequence[Path], stored: Mapping[Path, tuple[object, datetime]]) -> list[Path]:
    """Files without an embedding or changed after it was computed (blocking: stats)."""
    todo = []
    for file in files:
        entry = stored.get(file)
        if entry is None or file.stat().st_mtime > entry[1].timestamp():
            todo.append(file)
    return todo


def _encode_files(cnn: CNN, files: Sequence[Path]) -> dict[Path, list[float]]:
    """Encode single files; unreadable ones are logged and skipped (blocking)."""
    from yamm.apps.duplicate_finder.features import to_vector

    encoded = {}
    for file in files:
        try:
            encoded[file] = to_vector(cnn.encode_image(image_file=file))
        except (OSError, ValueError) as exc:
            log.warning("cannot encode %s: %s", file, exc)
    return encoded


async def scan_files(
    session: AsyncSession,
    cnn: CNN,
    files: Sequence[Path],
    *,
    min_similarity: float = 1 - DEFAULT_MAX_DISTANCE,
) -> tuple[int, int, ScanResult]:
    """Find duplicates among ``files``; only new or changed files are encoded.

    Returns ``(images compared, images newly encoded, matches)``.
    """
    import numpy as np

    from yamm.apps.duplicate_finder.features import MODEL_NAME

    stored = await stored_embeddings(session, files, MODEL_NAME)
    todo = await asyncio.to_thread(_outdated, files, stored)
    encoded = await asyncio.to_thread(_encode_files, cnn, todo)
    await upsert_embeddings(session, encoded, MODEL_NAME)

    vectors = {path: vec for path, (vec, _) in stored.items()} | encoded
    if len(vectors) < 2:
        return len(vectors), len(encoded), {}
    encoding_map = {str(p): np.asarray(v, dtype=np.float32) for p, v in vectors.items()}
    result = await asyncio.to_thread(
        cnn.find_duplicates,
        encoding_map=encoding_map,
        min_similarity_threshold=min_similarity,
        scores=True,
        num_sim_workers=1,
    )
    return len(vectors), len(encoded), _to_matches(Path("/"), result)
