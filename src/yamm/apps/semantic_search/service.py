"""Service layer: find catalog images without a current embedding, encode and store them.

Database functions take an :class:`AsyncSession`; the caller owns the transaction. The
encoder is injected, so this module never imports torch.

A file is encoded once; its vector is stored for every catalog image of the file (the
Darktable versions share it). An embedding is outdated when the model differs or the
file changed after it was computed.
"""

import asyncio
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from itertools import batched
from pathlib import Path

from PIL import Image
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.duplicate_finder.service import ScanProgress
from yamm.apps.semantic_search.encoder import ImageTextEncoder
from yamm.apps.semantic_search.models import ImageClipEmbedding
from yamm.apps.thumbnail_viewer.models import DAMAGE_UNREADABLE, CatalogImage
from yamm.shared.files import file_times
from yamm.shared.jobs import CancelToken
from yamm.shared.logging import get_logger
from yamm.shared.media import open_picture
from yamm.shared.thumbnails import tolerant_decoding

log = get_logger(__name__)

#: images read at most this big before encoding (the model works on 224 px)
_READ_SIZE = (512, 512)
#: files encoded between two checkpoints (stored embeddings survive a cancel or restart)
ENCODE_CHUNK = 100
_UPSERT_CHUNK = 1000
_LOOKUP_CHUNK = 5000


@dataclass(frozen=True, slots=True)
class CatalogFile:
    """An image file of the catalog and its catalog images (lowest id first)."""

    path: Path
    image_ids: tuple[int, ...]
    #: the JPEG of a RAW+JPEG pair (its thumbnail is rendered from it)
    companion: Path | None = None
    #: second of a video's poster frame chosen by hand
    poster: float | None = None


#: returns the file to read for a catalog file (e.g. its cached thumbnail; blocking)
type SourceFile = Callable[[CatalogFile], Path]
type EncoderLoader = Callable[[], Awaitable[ImageTextEncoder]]


async def catalog_files(session: AsyncSession) -> list[CatalogFile]:
    """Return the readable files of all catalog images (rejected ones included).

    Some may be gone: :func:`encode_outdated` leaves them out when it asks for their times.
    """
    rows = await session.execute(
        select(
            CatalogImage.path,
            CatalogImage.id,
            CatalogImage.companion_path,
            CatalogImage.poster_time,
        )
        .where(
            CatalogImage.missing.is_(False),
            CatalogImage.file_damage.is_distinct_from(DAMAGE_UNREADABLE),
        )
        .order_by(CatalogImage.path, CatalogImage.id)
    )
    ids: dict[str, list[int]] = {}
    companions: dict[str, Path] = {}
    posters: dict[str, float] = {}
    for path, image_id, companion, poster in rows:
        ids.setdefault(path, []).append(image_id)
        if companion is not None:
            companions[path] = Path(companion)
        if poster is not None:
            posters.setdefault(path, poster)
    return [
        CatalogFile(Path(path), tuple(found), companions.get(path), posters.get(path))
        for path, found in ids.items()
    ]


async def stored_times(
    session: AsyncSession, image_ids: Sequence[int], model_name: str
) -> dict[int, datetime]:
    """Return when the embeddings of ``image_ids`` for ``model_name`` were computed."""
    found: dict[int, datetime] = {}
    for start in range(0, len(image_ids), _LOOKUP_CHUNK):
        rows = await session.execute(
            select(ImageClipEmbedding.image_id, ImageClipEmbedding.updated_at)
            .where(ImageClipEmbedding.image_id.in_(image_ids[start : start + _LOOKUP_CHUNK]))
            .where(ImageClipEmbedding.model_name == model_name)
        )
        found.update({image_id: updated for image_id, updated in rows})
    return found


def outdated(
    files: Sequence[CatalogFile], stored: Mapping[int, datetime], changed: Mapping[Path, float]
) -> list[CatalogFile]:
    """Files with a catalog image lacking an embedding, or changed (``changed``: when) since."""
    todo = []
    for file in files:
        times = [stored.get(image_id) for image_id in file.image_ids]
        if None in times or changed[file.path] > min(t.timestamp() for t in times if t):
            todo.append(file)
    return todo


async def upsert_embeddings(
    session: AsyncSession, embeddings: Mapping[CatalogFile, Sequence[float]], model_name: str
) -> int:
    """Store the vector of each file for all its catalog images; return the rows written.

    Catalog images removed meanwhile are skipped (their embedding would violate the
    foreign key).
    """
    wanted = [image_id for file in embeddings for image_id in file.image_ids]
    existing: set[int] = set()
    for start in range(0, len(wanted), _LOOKUP_CHUNK):
        chunk = wanted[start : start + _LOOKUP_CHUNK]
        existing.update(
            await session.scalars(select(CatalogImage.id).where(CatalogImage.id.in_(chunk)))
        )
    rows = [
        {"image_id": image_id, "embedding": list(vector), "model_name": model_name}
        for file, vector in embeddings.items()
        for image_id in file.image_ids
        if image_id in existing
    ]
    for start in range(0, len(rows), _UPSERT_CHUNK):
        stmt = insert(ImageClipEmbedding).values(rows[start : start + _UPSERT_CHUNK])
        stmt = stmt.on_conflict_do_update(
            index_elements=[ImageClipEmbedding.image_id],
            set_={
                "embedding": stmt.excluded.embedding,
                "model_name": stmt.excluded.model_name,
                "updated_at": func.now(),
            },
        )
        await session.execute(stmt)
    return len(rows)


def read_image(path: Path, poster: float | None = None) -> Image.Image:
    """Decode ``path`` as a small RGB image; a truncated file is read in tolerant mode.

    ``poster``: the second of a video's poster frame chosen by hand.
    """
    try:
        return _decode(path, poster)
    except OSError:
        with tolerant_decoding():
            return _decode(path, poster)


def _decode(path: Path, poster: float | None) -> Image.Image:
    with open_picture(path, max(_READ_SIZE), poster) as image:
        image.draft("RGB", _READ_SIZE)  # JPEG: decode at a reduced scale
        image.thumbnail(_READ_SIZE)
        return image.convert("RGB")


def _encode_files(
    encoder: ImageTextEncoder,
    files: Sequence[CatalogFile],
    progress: ScanProgress,
    cancel: CancelToken | None,
    started: float,
    source: SourceFile | None,
    batch_size: int,
) -> dict[CatalogFile, list[float]]:
    """Encode ``files`` in batches; unreadable ones are logged and skipped (blocking).

    Stops early (returning what is done) once ``cancel`` is requested.
    """
    encoded: dict[CatalogFile, list[float]] = {}
    for batch in batched(files, batch_size, strict=False):
        if cancel is not None and cancel.requested:
            break
        readable, images = [], []
        for file in batch:
            try:
                images.append(
                    read_image(source(file))
                    if source is not None
                    else read_image(file.path, file.poster)
                )
                readable.append(file)
            except (OSError, ValueError, Image.DecompressionBombError) as exc:
                progress.unreadable += 1
                log.warning("cannot read %s: %s", file.path, exc)
        if images:
            encoded.update(zip(readable, encoder.encode_images(images), strict=True))
            progress.encoded += len(images)
        rate = progress.processed / max(time.monotonic() - started, 1e-6)
        progress.eta_seconds = round((progress.to_encode - progress.processed) / rate, 1)
    return encoded


async def encode_outdated(
    session: AsyncSession,
    load_encoder: EncoderLoader,
    files: Sequence[CatalogFile],
    model_name: str,
    *,
    progress: ScanProgress | None = None,
    cancel: CancelToken | None = None,
    checkpoint: Callable[[], Awaitable[None]] | None = None,
    source: SourceFile | None = None,
    batch_size: int = 16,
) -> int:
    """Encode the files of ``files`` without a current embedding of ``model_name``.

    ``source`` gives the file to read for each file (e.g. its thumbnail). ``load_encoder``
    is only awaited when there is something to encode. New embeddings are stored every
    :data:`ENCODE_CHUNK` files, followed by ``checkpoint`` (e.g. a commit), so a
    cancelled or interrupted run keeps them; ``cancel`` stops with
    :class:`~yamm.shared.jobs.JobCancelledError` after storing what was encoded.
    Files that do not exist are left out (``progress.total`` counts the others).
    Returns the number of files encoded.
    """
    progress = progress if progress is not None else ScanProgress()
    progress.phase, progress.total = "checking", len(files)
    check = cancel.check if cancel is not None else None
    changed = await asyncio.to_thread(file_times, [file.path for file in files], check)
    files = [file for file in files if file.path in changed]
    progress.total = len(files)
    ids = [image_id for file in files for image_id in file.image_ids]
    stored = await stored_times(session, ids, model_name)
    todo = outdated(files, stored, changed)
    progress.reused, progress.to_encode = len(files) - len(todo), len(todo)
    if not todo:
        return 0

    progress.phase = "loading"
    encoder = await load_encoder()
    if encoder.model_name != model_name:
        raise ValueError(f"encoder runs {encoder.model_name}, expected {model_name}")
    if cancel is not None:
        cancel.check()
    progress.phase = "encoding"
    started = time.monotonic()
    for chunk in batched(todo, ENCODE_CHUNK, strict=False):
        done = await asyncio.to_thread(
            _encode_files, encoder, chunk, progress, cancel, started, source, batch_size
        )
        await upsert_embeddings(session, done, model_name)
        if checkpoint is not None:
            await checkpoint()
        if cancel is not None:
            cancel.check()
    progress.eta_seconds = 0.0
    return progress.encoded
