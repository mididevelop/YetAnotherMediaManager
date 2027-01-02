"""Service layer: store embeddings, query duplicates in SQL, batch-scan folders.

Database functions take an :class:`AsyncSession`; the caller owns the transaction
(e.g. :func:`yamm.shared.database.session_scope`). The CNN is injected, so this module
does not import torch unless the folder functions (method C) are used.
"""

import asyncio
import time
from collections import defaultdict
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.duplicate_finder.models import MODEL_NAME, ImageEmbedding
from yamm.shared.files import file_times
from yamm.shared.jobs import CancelToken
from yamm.shared.logging import get_logger
from yamm.shared.thumbnails import tolerant_decoding
from yamm.shared.vector_search import prepare_scan

if TYPE_CHECKING:
    import numpy as np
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
    await prepare_scan(session, limit)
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
    from yamm.apps.duplicate_finder.features import encode_folder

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
    from yamm.apps.duplicate_finder.features import to_vector

    root = folder.absolute()  # noqa: ASYNC240 - only the working directory, no disk access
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


async def stored_times(
    session: AsyncSession, files: Sequence[Path], model_name: str
) -> dict[Path, datetime]:
    """Return when the embeddings of ``files`` for ``model_name`` were computed.

    Much cheaper than :func:`stored_embeddings`: the vectors stay in the database.
    """
    found: dict[Path, datetime] = {}
    keys = [str(f) for f in files]
    for start in range(0, len(keys), _LOOKUP_CHUNK):
        rows = await session.execute(
            select(ImageEmbedding.file_path, ImageEmbedding.updated_at)
            .where(ImageEmbedding.file_path.in_(keys[start : start + _LOOKUP_CHUNK]))
            .where(ImageEmbedding.model_name == model_name)
        )
        found.update({Path(path): updated for path, updated in rows})
    return found


def _outdated(changed: Mapping[Path, float], stored: Mapping[Path, datetime]) -> list[Path]:
    """Files without an embedding or changed (``changed``: when) after it was computed."""
    return [
        file
        for file, time in changed.items()
        if (computed := stored.get(file)) is None or time > computed.timestamp()
    ]


#: files encoded between two checkpoints (stored embeddings survive a cancel or restart)
ENCODE_CHUNK = 100


@dataclass(slots=True)
class ScanProgress:
    """Live state of a scan of a file list (read by the UI while the job runs).

    ``phase``: ``queued``, ``checking`` (stored embeddings, file times), ``loading``
    (CNN weights, only when files need encoding), ``encoding``, ``comparing`` (scans
    only), ``done``.
    """

    phase: str = "queued"
    total: int = 0
    #: files whose stored embedding is still current
    reused: int = 0
    to_encode: int = 0
    encoded: int = 0
    unreadable: int = 0
    #: estimated seconds until all files are encoded (``None`` until measurable)
    eta_seconds: float | None = None

    @property
    def processed(self) -> int:
        """Files of ``to_encode`` handled so far (encoded or unreadable)."""
        return self.encoded + self.unreadable


def group_by_name(files: Iterable[Path], *, with_extension: bool = True) -> list[list[Path]]:
    """Group files of the same name (ignoring case; ``with_extension=False``: the stem).

    Only groups of at least two files are returned, sorted by name.
    """
    by_name: dict[str, list[Path]] = defaultdict(list)
    for path in files:
        by_name[(path.name if with_extension else path.stem).casefold()].append(path)
    return [sorted(group) for _, group in sorted(by_name.items()) if len(group) > 1]


#: returns the file to read for an image file (e.g. its cached thumbnail; blocking)
type SourceFile = Callable[[Path], Path]


def _encode_image(cnn: CNN, path: Path) -> np.ndarray | None:
    """Return the CNN vector of ``path``, ``None`` if imagededup cannot read it.

    imagededup logs unreadable files and returns ``None``, although its annotation
    promises an array.
    """
    return cnn.encode_image(image_file=path)


def _encode_files(
    cnn: CNN,
    files: Sequence[Path],
    progress: ScanProgress,
    cancel: CancelToken | None,
    started: float,
    source: SourceFile | None = None,
) -> dict[Path, list[float]]:
    """Encode single files; unreadable ones are logged and skipped (blocking).

    Truncated files are encoded in Pillow's tolerant mode (the missing part is grey).
    ``source`` gives the file actually read (default: the file itself).

    Stops early (returning what is done) once ``cancel`` is requested.
    """
    from yamm.apps.duplicate_finder.features import to_vector

    encoded = {}
    for file in files:
        if cancel is not None and cancel.requested:
            break
        try:
            read = source(file) if source is not None else file
            # imagededup logs unreadable files and returns None; a truncated file is read
            # in tolerant mode (the missing part is grey)
            vector = _encode_image(cnn, read)
            if vector is None:
                with tolerant_decoding():
                    vector = _encode_image(cnn, read)
            if vector is None:
                raise ValueError("image cannot be read")
            encoded[file] = to_vector(vector)
            progress.encoded += 1
        except (OSError, ValueError) as exc:
            progress.unreadable += 1
            log.warning("cannot encode %s: %s", file, exc)
        rate = progress.processed / max(time.monotonic() - started, 1e-6)
        progress.eta_seconds = round((progress.to_encode - progress.processed) / rate, 1)
    return encoded


type CnnLoader = Callable[[], Awaitable[CNN]]


async def encode_outdated(
    session: AsyncSession,
    load_cnn: CnnLoader,
    files: Sequence[Path],
    *,
    progress: ScanProgress | None = None,
    cancel: CancelToken | None = None,
    checkpoint: Callable[[], Awaitable[None]] | None = None,
    source: SourceFile | None = None,
    model_suffix: str = "",
) -> tuple[list[Path], dict[Path, list[float]]]:
    """Encode the files of ``files`` without a current embedding and store them.

    Files that do not exist are left out (``progress.total`` counts the others).
    ``source`` gives the file to read for each file (e.g. its thumbnail); the embedding
    is stored for the file itself, its model name extended by ``model_suffix``
    (embeddings of thumbnails and of files differ too much to be compared with each
    other). ``load_cnn`` is only awaited when there is something to encode. New
    embeddings are stored every :data:`ENCODE_CHUNK` files, followed by
    ``checkpoint`` (e.g. a commit), so a cancelled or interrupted run keeps them;
    ``cancel`` stops with :class:`~yamm.shared.jobs.JobCancelledError` after storing
    what was encoded.
    Returns ``(files whose stored embedding is current, newly encoded embeddings)``.
    """
    model_name = MODEL_NAME + model_suffix
    progress = progress if progress is not None else ScanProgress()
    progress.phase, progress.total = "checking", len(files)
    stored = await stored_times(session, files, model_name)
    check = cancel.check if cancel is not None else None
    changed = await asyncio.to_thread(file_times, files, check)
    todo = _outdated(changed, stored)
    outdated = set(todo)
    reused = [file for file in changed if file not in outdated]
    progress.total, progress.reused, progress.to_encode = len(changed), len(reused), len(todo)
    if not todo:
        return reused, {}

    progress.phase = "loading"
    cnn = await load_cnn()
    if cancel is not None:
        cancel.check()
    progress.phase = "encoding"
    encoded: dict[Path, list[float]] = {}
    started = time.monotonic()
    for start in range(0, len(todo), ENCODE_CHUNK):
        chunk = todo[start : start + ENCODE_CHUNK]
        done = await asyncio.to_thread(_encode_files, cnn, chunk, progress, cancel, started, source)
        await upsert_embeddings(session, done, model_name)
        if checkpoint is not None:
            await checkpoint()
        encoded |= done
        if cancel is not None:
            cancel.check()
    progress.eta_seconds = 0.0
    return reused, encoded


async def scan_files(
    session: AsyncSession,
    load_cnn: CnnLoader,
    files: Sequence[Path],
    *,
    min_similarity: float = 1 - DEFAULT_MAX_DISTANCE,
    progress: ScanProgress | None = None,
    cancel: CancelToken | None = None,
    checkpoint: Callable[[], Awaitable[None]] | None = None,
    source: SourceFile | None = None,
    model_suffix: str = "",
) -> tuple[int, int, ScanResult]:
    """Find duplicates among ``files``; only new or changed files are encoded.

    Encoding, storing and cancelling work as in :func:`encode_outdated`.
    Returns ``(images compared, images newly encoded, matches)``.
    """
    import numpy as np

    progress = progress if progress is not None else ScanProgress()
    reused, encoded = await encode_outdated(
        session,
        load_cnn,
        files,
        progress=progress,
        cancel=cancel,
        checkpoint=checkpoint,
        source=source,
        model_suffix=model_suffix,
    )
    if cancel is not None:
        cancel.check()

    progress.phase = "comparing"
    stored = await stored_embeddings(session, reused, MODEL_NAME + model_suffix)
    vectors = {path: vector for path, (vector, _) in stored.items()} | encoded
    if len(vectors) < 2:
        return len(vectors), len(encoded), {}
    encoding_map = {str(p): np.asarray(v, dtype=np.float32) for p, v in vectors.items()}
    cnn = await load_cnn()
    result = await asyncio.to_thread(
        cnn.find_duplicates,
        # imagededup annotates ``Dict[str, list]`` but works on (and itself builds) arrays
        encoding_map=encoding_map,  # pyright: ignore[reportArgumentType]
        min_similarity_threshold=min_similarity,
        scores=True,
        num_sim_workers=1,
    )
    return len(vectors), len(encoded), _to_matches(Path("/"), result)
