"""Let the vision-language model suggest names for the topics of the semantic search.

The model sees a few typical images of a topic side by side and names several short titles
for what they share; SigLIP then ranks the titles: the best one is close to the topic's
centre and, at the same time, closer to it than to the other topics ("Hund im Gras" rather
than "Natur"). The titles are stored as suggestions (``image_clusters.suggestions``); a
topic gets its name only by a click.
"""

import asyncio
import re
import time
from collections.abc import Awaitable, Callable, Collection, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pgvector.sqlalchemy import HALFVEC
from PIL import Image
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from yamm.apps.captioner.model import Captioner
from yamm.apps.captioner.service import (
    CaptionerLoader,
    CaptionProgress,
    CaptionResult,
    read_image,
)
from yamm.apps.semantic_search.models import ImageClipEmbedding, ImageCluster, ImageClusterMember
from yamm.apps.thumbnail_viewer.models import MEDIA_IMAGE, CatalogImage
from yamm.shared.database import affected_rows
from yamm.shared.jobs import CancelToken
from yamm.shared.logging import get_logger

if TYPE_CHECKING:
    import numpy as np

log = get_logger(__name__)

#: images of a topic shown to the model, and how they are laid out
SHEET_IMAGES, SHEET_COLUMNS = 6, 3
#: edge of one image on the sheet (more hardly improves the titles, but takes far longer)
SHEET_TILE = 160
#: titles asked for and kept at most
MAX_TITLES = 4
#: longer lines are sentences, not titles
MAX_WORDS, MAX_LENGTH = 6, 60

# words for the sheet itself ("Kontaktbogen", "Gruppe") would come back as titles
_QUESTIONS = {
    "de": (
        "Mehrere Bilder nebeneinander. Was zeigen sie alle? Nenne {count} verschiedene kurze "
        "deutsche Titel aus 1 bis 4 Wörtern für das gemeinsame Motiv, zum Beispiel "
        "„Segelboote am Abend“. Sei konkret: Welches Ding, Tier oder welcher Ort ist zu "
        "sehen? Keine Personennamen. Ein Titel je Zeile, sonst nichts."
    ),
    "en": (
        "Several images side by side. What do they all show? Name {count} different short "
        "English titles of 1 to 4 words for the common subject, for example "
        '"Sailing boats at dusk". Be specific: which thing, animal or place is shown? No '
        "names of people. One title per line, nothing else."
    ),
}

#: returns the vectors of texts (the encoder of the search by content)
type TextsEncoder = Callable[[Sequence[str]], Awaitable[list[list[float]]]]


def question(language: str) -> str:
    """Return the request to the model in ``language``."""
    return _QUESTIONS[language].format(count=MAX_TITLES)


def parse_titles(answer: str) -> list[str]:
    """Return the titles in ``answer``, one per line, without numbering, quotes and sentences."""
    titles: dict[str, str] = {}
    for line in answer.replace("**", "").splitlines():
        title = " ".join(re.sub(r"^[\W\d_]+|[\W_]+$", "", line).split())
        if title and len(title) <= MAX_LENGTH and len(title.split()) <= MAX_WORDS:
            titles.setdefault(title.casefold(), title[0].upper() + title[1:])
    return list(titles.values())[:MAX_TITLES]


def typical[T](nearest_first: Sequence[T], count: int = SHEET_IMAGES) -> list[T]:
    """Pick ``count`` items spread over the half nearest to the centre.

    The very nearest ones alone are often near-duplicates of each other.
    """
    pool = nearest_first[: max(count, len(nearest_first) // 2)]
    if len(pool) <= count:
        return list(pool)
    return [pool[round(i * (len(pool) - 1) / (count - 1))] for i in range(count)]


def contact_sheet(images: Sequence[Image.Image], tile: int = SHEET_TILE) -> Image.Image:
    """Return the images side by side, each centred on a ``tile`` x ``tile`` field."""
    columns = min(len(images), SHEET_COLUMNS)
    rows = -(-len(images) // SHEET_COLUMNS)
    sheet = Image.new("RGB", (columns * tile, rows * tile), "black")
    for index, image in enumerate(images):
        row, column = divmod(index, SHEET_COLUMNS)
        sheet.paste(
            image,
            (column * tile + (tile - image.width) // 2, row * tile + (tile - image.height) // 2),
        )
    return sheet


def rank_titles(
    titles: Sequence[str],
    vectors: Sequence[Sequence[float]],
    centre: np.ndarray,
    others: Sequence[np.ndarray],
    taken: Collection[str] = (),
) -> list[str]:
    """Order ``titles`` by how much better they fit ``centre`` than the other topics.

    ``others``: the centres of the other topics (unit vectors, like ``centre``). Titles another
    topic has already (``taken``, case-folded) go to the end.
    """
    import numpy as np

    texts = np.asarray([list(v) for v in vectors], dtype=np.float64)
    scores = texts @ centre
    if others:
        scores = scores - (texts @ np.stack(others).T).mean(axis=1)
    order = sorted(
        range(len(titles)), key=lambda i: (titles[i].casefold() in taken, -float(scores[i]))
    )
    return [titles[i] for i in order]


async def _centres(session: AsyncSession) -> Mapping[int, np.ndarray]:
    """Return the centre of every topic as a unit vector."""
    import numpy as np

    mean = func.avg(ImageClipEmbedding.embedding, type_=HALFVEC())
    rows: Sequence[Any] = (
        await session.execute(
            select(ImageClusterMember.cluster_id, mean)
            .join(ImageClipEmbedding, ImageClipEmbedding.image_id == ImageClusterMember.image_id)
            .group_by(ImageClusterMember.cluster_id)
        )
    ).all()
    centres: dict[int, np.ndarray] = {}
    for cluster_id, value in rows:
        vector = np.asarray(list(value), dtype=np.float64)
        centres[cluster_id] = vector / max(float(np.linalg.norm(vector)), 1e-12)
    return centres


async def _images(session: AsyncSession, cluster_id: int, centre: np.ndarray) -> list[Path]:
    """Return the topic's present image files, nearest to its centre first (no videos)."""
    rows = await session.scalars(
        select(CatalogImage.path)
        .join(ImageClusterMember, ImageClusterMember.image_id == CatalogImage.id)
        .join(ImageClipEmbedding, ImageClipEmbedding.image_id == CatalogImage.id)
        .where(
            ImageClusterMember.cluster_id == cluster_id,
            CatalogImage.missing.is_(False),
            CatalogImage.media_type == MEDIA_IMAGE,
        )
        .order_by(ImageClipEmbedding.embedding.cosine_distance(centre.tolist()), CatalogImage.id)
    )
    return [Path(p) for p in rows]


def _read_sheet(paths: Sequence[Path]) -> Image.Image | None:
    """Return the sheet of the readable ``paths`` (``None``: none is; blocking)."""
    images = []
    for path in paths:
        try:
            images.append(read_image(path, SHEET_TILE))
        except (OSError, ValueError, Image.DecompressionBombError) as exc:
            log.warning("cannot read %s: %s", path, exc)
    return contact_sheet(images) if images else None


async def _taken(session: AsyncSession, cluster_id: int) -> set[str]:
    """Return the names and best suggestions of the other topics, case-folded."""
    rows = await session.execute(
        select(ImageCluster.name, ImageCluster.suggestions).where(ImageCluster.id != cluster_id)
    )
    return {n.casefold() for name, suggestions in rows for n in (name, *suggestions[:1])}


async def suggest_topic_names(
    session_factory: async_sessionmaker[AsyncSession],
    load_captioner: CaptionerLoader,
    encode_texts: TextsEncoder,
    language: str,
    progress: CaptionProgress,
    cancel: CancelToken | None = None,
) -> CaptionResult:
    """Suggest names for the topics ``progress.image_ids`` (their ids; see the module).

    ``written`` counts topics that got suggestions, ``skipped`` topics a rebuild replaced
    meanwhile and topics without a present image, ``failed`` unreadable files and unusable
    answers. Each topic is committed on its own; no session is open while the model works.
    """
    async with session_factory() as session:
        centres = await _centres(session)
    captioner: Captioner | None = None
    started = time.monotonic()
    for cluster_id in progress.image_ids:
        if cancel is not None:
            cancel.check()
        paths: list[Path] = []
        if (centre := centres.get(cluster_id)) is not None:
            async with session_factory() as session:
                paths = typical(await _images(session, cluster_id, centre))
        if centre is None or not paths:
            progress.skipped += 1
        elif (sheet := await asyncio.to_thread(_read_sheet, paths)) is None:
            progress.failed += 1
        else:
            if captioner is None:
                progress.phase = "loading"
                captioner = await load_captioner()
                progress.phase = "describing"
                started = time.monotonic()
            titles = parse_titles(await asyncio.to_thread(captioner.ask, sheet, question(language)))
            if titles:
                vectors = await encode_texts(titles)
                async with session_factory() as session:
                    titles = rank_titles(
                        titles,
                        vectors,
                        centre,
                        [c for other, c in centres.items() if other != cluster_id],
                        await _taken(session, cluster_id),
                    )
                    stored = await session.execute(
                        update(ImageCluster)
                        .where(ImageCluster.id == cluster_id)
                        .values(suggestions=titles)
                    )
                    cover = await session.scalar(
                        select(ImageCluster.cover_id).where(ImageCluster.id == cluster_id)
                    )
                    await session.commit()
                if affected_rows(stored):
                    progress.written += 1
                    progress.last_image_id, progress.last_title = cover, titles[0]
                else:  # a rebuild replaced the topics while the model was looking
                    progress.skipped += 1
            else:
                log.warning("no usable title for topic %d", cluster_id)
                progress.failed += 1
        progress.processed += 1
        if captioner is not None:
            rate = (progress.written + progress.failed) / max(time.monotonic() - started, 1e-6)
            if rate:
                progress.eta_seconds = round((progress.total - progress.processed) / rate, 1)
    progress.phase, progress.eta_seconds = "done", 0.0
    return CaptionResult(progress.total, progress.written, progress.skipped, progress.failed)
