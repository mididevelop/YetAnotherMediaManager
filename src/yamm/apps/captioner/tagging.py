"""Let the vision-language model choose tags for catalog images from the catalog's own tags.

The model sees an image and the catalog's most used tags and names those that fit; only
names from that list count. The choices are stored as proposals (``tag_proposals``, a new
run replaces the old ones of an image) and shown among the tag suggestions; they never
become tags without a click. Tags an image has already (or a sub-tag of) are not proposed.
"""

import asyncio
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from PIL import Image
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from yamm.apps.captioner.model import Captioner
from yamm.apps.captioner.models import TagProposal
from yamm.apps.captioner.service import (
    CaptionerLoader,
    CaptionProgress,
    CaptionResult,
    read_image,
)
from yamm.apps.darktable_manager.tags import INTERNAL_PREFIX
from yamm.apps.thumbnail_viewer.models import (
    MEDIA_VIDEO,
    CatalogImage,
    CatalogImageTag,
    CatalogTag,
    CatalogTagClosure,
)
from yamm.shared.jobs import CancelToken
from yamm.shared.logging import get_logger

log = get_logger(__name__)

#: tags offered to the model at most (the most used ones)
MAX_CANDIDATES = 150
#: tags proposed per image at most
MAX_PROPOSALS = 6

_QUESTIONS = {
    "de": (
        "Welche dieser Tags passen zu diesem Bild? Wähle höchstens {limit} aus der Liste, "
        "nur Tags, die klar zu sehen oder gemeint sind. Antworte nur mit den Tags, durch "
        "Semikolon getrennt, genau wie in der Liste, oder mit „keine“.\nTags: {tags}"
    ),
    "en": (
        "Which of these tags fit this image? Choose at most {limit} from the list, only tags "
        "that are clearly shown or meant. Answer with the tags only, separated by semicolons, "
        'exactly as in the list, or with "none".\nTags: {tags}'
    ),
}


@dataclass(frozen=True, slots=True)
class TagProposalOptions:
    """What a proposal run does."""

    #: replace the proposals of images that have some
    overwrite: bool = True
    #: language of the question
    language: str = "de"


def question(language: str, paths: Sequence[str]) -> str:
    """Return the request offering the tag ``paths`` (``"|"`` shown as ``" > "``)."""
    return _QUESTIONS[language].format(limit=MAX_PROPOSALS, tags="; ".join(paths))


def parse_choice(answer: str, candidates: Mapping[str, int]) -> list[int]:
    """Return the tag ids named in ``answer`` (``candidates``: shown name -> tag id).

    Names are compared case-insensitively; anything not offered is ignored, order kept.
    """
    wanted = {name.lower(): tag_id for name, tag_id in candidates.items()}
    chosen: list[int] = []
    for part in answer.replace("\n", ";").split(";"):
        name = part.strip().strip("\"'„“”«»`*-• ").lower()
        if (tag_id := wanted.get(name)) is not None and tag_id not in chosen:
            chosen.append(tag_id)
    return chosen[:MAX_PROPOSALS]


async def candidate_tags(session: AsyncSession, limit: int = MAX_CANDIDATES) -> dict[str, int]:
    """Return shown name -> tag id of the most used user tags (Darktable's own left out).

    The name is the tag path with ``" > "``; usage counts images with the tag or a sub-tag.
    """
    usage = (
        select(CatalogTagClosure.ancestor_id.label("tag_id"), func.count().label("images"))
        .join(CatalogImageTag, CatalogImageTag.tag_id == CatalogTagClosure.descendant_id)
        .group_by(CatalogTagClosure.ancestor_id)
        .subquery()
    )
    rows = await session.execute(
        select(CatalogTag.id, CatalogTag.path)
        .join(usage, usage.c.tag_id == CatalogTag.id)
        .where(~CatalogTag.path.startswith(INTERNAL_PREFIX), CatalogTag.path != "darktable")
        .order_by(usage.c.images.desc(), CatalogTag.path)
        .limit(limit)
    )
    return {path.replace("|", " > "): tag_id for tag_id, path in rows}


async def _owned(session: AsyncSession, image_id: int) -> set[int]:
    """Tags of the image, including the parents of its tags."""
    rows = await session.scalars(
        select(CatalogTagClosure.ancestor_id)
        .join(CatalogImageTag, CatalogImageTag.tag_id == CatalogTagClosure.descendant_id)
        .where(CatalogImageTag.image_id == image_id)
    )
    return set(rows)


async def store_proposals(
    session: AsyncSession, image_id: int, tag_ids: Sequence[int], model: str | None
) -> None:
    """Replace the proposals of an image (no commit)."""
    await session.execute(delete(TagProposal).where(TagProposal.image_id == image_id))
    session.add_all(TagProposal(image_id=image_id, tag_id=t, model=model) for t in tag_ids)


async def propose_tags(
    session_factory: async_sessionmaker[AsyncSession],
    load_captioner: CaptionerLoader,
    image_size: int,
    options: TagProposalOptions,
    progress: CaptionProgress,
    cancel: CancelToken | None = None,
) -> CaptionResult:
    """Propose tags for ``progress.image_ids`` from ``progress.processed`` on.

    ``written`` counts images that got proposals, ``skipped`` videos, missing images and
    (without ``overwrite``) images that have proposals. Each image is committed on its
    own. The model is loaded only once an image needs it.
    """
    async with session_factory() as session:
        candidates = await candidate_tags(session)
    captioner: Captioner | None = None
    started, done_before = time.monotonic(), progress.processed
    for image_id in progress.image_ids[progress.processed :]:
        if cancel is not None:
            cancel.check()
        async with session_factory() as session:
            image = await session.get(CatalogImage, image_id)
            known = (
                image is not None
                and not options.overwrite
                and await session.scalar(
                    select(func.count()).where(TagProposal.image_id == image_id)
                )
            )
            if image is None or image.missing or image.media_type == MEDIA_VIDEO or known:
                progress.skipped += 1
            elif not candidates:
                progress.skipped += 1
            else:
                if captioner is None:
                    progress.phase = "loading"
                    captioner = await load_captioner()
                    progress.phase = "describing"
                    started, done_before = time.monotonic(), progress.processed
                owned = await _owned(session, image_id)
                offered = {n: t for n, t in candidates.items() if t not in owned}
                try:
                    picture = await asyncio.to_thread(read_image, Path(image.path), image_size)
                    answer = await asyncio.to_thread(
                        captioner.ask, picture, question(options.language, list(offered))
                    )
                except (OSError, ValueError, Image.DecompressionBombError) as exc:
                    log.warning("cannot propose tags for %s: %s", image.path, exc)
                    progress.failed += 1
                else:
                    chosen = parse_choice(answer, offered)
                    await store_proposals(session, image_id, chosen, captioner.model_name)
                    await session.commit()
                    if chosen:
                        progress.written += 1
                    progress.last_image_id = image_id
        progress.processed += 1
        if (handled := progress.processed - done_before) and captioner is not None:
            rate = handled / max(time.monotonic() - started, 1e-6)
            progress.eta_seconds = round((progress.total - progress.processed) / rate, 1)
    progress.phase, progress.eta_seconds = "done", 0.0
    return CaptionResult(progress.total, progress.written, progress.skipped, progress.failed)
