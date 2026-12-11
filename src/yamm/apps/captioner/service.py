"""Caption catalog images: read each image, ask the model, store title and description.

Fields that already have a text are kept unless ``overwrite`` is set; an image with
nothing to fill is skipped without loading the model. Every image is committed on its
own, so a cancelled or interrupted run keeps what is done.
"""

import asyncio
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from yamm.apps.captioner.model import Caption, Captioner
from yamm.apps.prompt_manager.models import Prompt, PromptImage
from yamm.apps.thumbnail_viewer.editing import MAX_TEXT, ImageEdit, edit_images
from yamm.apps.thumbnail_viewer.models import MEDIA_IMAGE, CatalogImage
from yamm.shared.jobs import CancelToken
from yamm.shared.logging import get_logger
from yamm.shared.media import open_picture
from yamm.shared.thumbnails import tolerant_decoding

log = get_logger(__name__)

#: catalog fields the captioner writes
FIELDS = ("title", "description")

type CaptionerLoader = Callable[[], Awaitable[Captioner]]


@dataclass(frozen=True, slots=True)
class CaptionOptions:
    """What a captioning run writes."""

    #: fields to fill (of :data:`FIELDS`)
    fields: tuple[str, ...] = FIELDS
    #: replace texts the images have already
    overwrite: bool = False
    #: hand the linked prompt to the model as a hint
    use_prompt: bool = True


@dataclass(slots=True)
class CaptionProgress:
    """Live state of a captioning run (read by the UI while the job runs).

    ``phase``: ``queued``, ``loading`` (model weights), ``describing``, ``done``.
    """

    #: the images of the run, in order (kept for resuming after a restart)
    image_ids: list[int] = field(default_factory=list)
    phase: str = "queued"
    #: images handled so far (from the start of ``image_ids``)
    processed: int = 0
    #: images that got a text
    written: int = 0
    #: images with nothing to fill, removed meanwhile or with a missing file
    skipped: int = 0
    #: images the model could not read or describe
    failed: int = 0
    #: estimated seconds until all images are done (``None`` until measurable)
    eta_seconds: float | None = None
    #: the image described last and its new title (shown while the job runs)
    last_image_id: int | None = None
    last_title: str | None = None

    @property
    def total(self) -> int:
        """Images of the run."""
        return len(self.image_ids)


@dataclass(frozen=True, slots=True)
class CaptionResult:
    """Outcome of a finished run."""

    images: int
    written: int
    skipped: int
    failed: int


def read_image(path: Path, size: int) -> Image.Image:
    """Decode ``path`` as an RGB image of at most ``size`` px (tolerant if truncated)."""

    def decode() -> Image.Image:
        with open_picture(path, size) as image:
            image.draft("RGB", (size, size))  # JPEG: decode at a reduced scale
            image.thumbnail((size, size))
            return image.convert("RGB")

    try:
        return decode()
    except OSError:
        with tolerant_decoding():
            return decode()


async def prompt_hint(session: AsyncSession, image_id: int) -> str | None:
    """Return the prompt the image was generated with (``None``: no linked prompt)."""
    return await session.scalar(
        select(Prompt.effective)
        .join(PromptImage, PromptImage.prompt_id == Prompt.id)
        .where(PromptImage.image_id == image_id)
    )


def _texts(caption: Caption, wanted: Sequence[str]) -> dict[str, str]:
    """Return the caption's texts for the ``wanted`` fields (empty ones left out)."""
    texts = {"title": caption.title, "description": caption.description}
    return {f: text[:MAX_TEXT] for f in wanted if (text := texts.get(f))}


async def caption_images(
    session_factory: async_sessionmaker[AsyncSession],
    load_captioner: CaptionerLoader,
    image_size: int,
    options: CaptionOptions,
    progress: CaptionProgress,
    cancel: CancelToken | None = None,
) -> CaptionResult:
    """Caption ``progress.image_ids`` from ``progress.processed`` on (see the module).

    ``load_captioner`` is awaited only once an image needs a text. ``cancel`` stops
    with :class:`~yamm.shared.jobs.JobCancelledError` after the current image.
    """
    captioner: Captioner | None = None
    started, done_before = time.monotonic(), progress.processed
    for image_id in progress.image_ids[progress.processed :]:
        if cancel is not None:
            cancel.check()
        async with session_factory() as session:
            image = await session.get(CatalogImage, image_id)
            wanted = [
                f
                for f in options.fields
                if image is not None and (options.overwrite or not getattr(image, f))
            ]
            if image is None or image.missing or image.media_type != MEDIA_IMAGE or not wanted:
                progress.skipped += 1
            else:
                if captioner is None:
                    progress.phase = "loading"
                    captioner = await load_captioner()
                    progress.phase = "describing"
                    started, done_before = time.monotonic(), progress.processed
                hint = await prompt_hint(session, image_id) if options.use_prompt else None
                try:
                    picture = await asyncio.to_thread(read_image, Path(image.path), image_size)
                    caption = await asyncio.to_thread(captioner.describe, picture, hint)
                except (OSError, ValueError, Image.DecompressionBombError) as exc:
                    log.warning("cannot caption %s: %s", image.path, exc)
                    progress.failed += 1
                else:
                    if texts := _texts(caption, wanted):
                        await edit_images(session, [image_id], ImageEdit(texts=texts))
                        await session.commit()
                        progress.written += 1
                        progress.last_image_id, progress.last_title = image_id, caption.title
                    else:
                        log.warning("no caption for %s: empty answer", image.path)
                        progress.failed += 1
        progress.processed += 1
        if (handled := progress.processed - done_before) and captioner is not None:
            rate = handled / max(time.monotonic() - started, 1e-6)
            progress.eta_seconds = round((progress.total - progress.processed) / rate, 1)
    progress.phase, progress.eta_seconds = "done", 0.0
    return CaptionResult(progress.total, progress.written, progress.skipped, progress.failed)
