"""Convert the prompt of a catalog image for other generators and store it as a proposal.

One run handles one image and the targets asked for (SDXL, Midjourney, Flux). The
proposals are saved beside the image (``prompt_suggestions``, one per image and target;
a new run replaces the old one); the sidecar and the original prompt stay as they are.
The model is only loaded when a target needs it (a keyword prompt for SDXL does not).
It sees the image (if it is a readable picture) and writes ``candidates`` answers per
target; the one kept is judged by its SigLIP similarity to the image's vector. For SDXL it
gets up to ``examples`` well-rated keyword prompts of the catalog, the nearest by SigLIP
first, as style examples (``specs/prompt-konvertierung.md`` 6).
"""

import asyncio
import logging
import math
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path

from PIL import Image
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from yamm.apps.captioner.model import Captioner
from yamm.apps.captioner.service import read_image
from yamm.apps.captioner.topics import TextsEncoder
from yamm.apps.prompt_manager.convert import (
    Conversion,
    Ranker,
    SourcePrompt,
    Target,
    TokenCounter,
    convert_prompt,
    estimate_tokens,
    example_text,
    needs_model,
)
from yamm.apps.prompt_manager.models import Prompt, PromptImage, PromptSuggestion
from yamm.apps.semantic_search.models import ImageClipEmbedding
from yamm.apps.thumbnail_viewer.models import MEDIA_IMAGE, CatalogImage
from yamm.shared.jobs import CancelToken
from yamm.shared.vector_search import prepare_scan

type RewriterLoader = Callable[[], Awaitable[Captioner]]

log = logging.getLogger(__name__)

#: nearest well-rated images looked at for style examples
EXAMPLE_SCAN = 60
#: an image counts as well rated from this many stars
EXAMPLE_RATING = 4


class NoPromptError(LookupError):
    """The image does not exist or has no linked prompt."""


@dataclass(slots=True)
class ConversionProgress:
    """Live state of a conversion run: ``queued``, ``loading``, ``converting``, ``done``."""

    image_id: int
    targets: list[str] = field(default_factory=list)
    phase: str = "queued"
    #: targets converted and saved so far
    saved: list[str] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class ConversionResult:
    """Outcome of a finished run."""

    image_id: int
    saved: list[str]


def details(conversion: Conversion) -> dict[str, object]:
    """Return what is stored in ``prompt_suggestions.details`` for a conversion."""
    found: dict[str, object] = {"path": "model" if conversion.rewritten else "mechanical"}
    if conversion.style is not None:
        found["style"] = str(conversion.style)
    if conversion.tokens is not None:
        found["tokens"] = conversion.tokens
    if conversion.generator is not None:
        found["generator"] = {
            key: value for key, value in asdict(conversion.generator).items() if value is not None
        }
    if conversion.candidates is not None:
        found["candidates"] = conversion.candidates
    if conversion.similarity is not None:
        found["similarity"] = conversion.similarity
    if conversion.repeated:
        found["repeated"] = conversion.repeated
    if conversion.flaws:
        found["flaws"] = list(conversion.flaws)
    if conversion.retried:
        found["retried"] = True
    if conversion.examples is not None:
        found["examples"] = conversion.examples
    if conversion.kept is not None:
        found["kept"] = conversion.kept
        found["missing"] = list(conversion.missing)
    return found


async def _picture(session: AsyncSession, image_id: int, size: int) -> Image.Image | None:
    """Return the image to show the model, or ``None`` (no picture, unreadable)."""
    row = (
        await session.execute(
            select(CatalogImage.path, CatalogImage.media_type).where(CatalogImage.id == image_id)
        )
    ).first()
    if row is None or row.media_type != MEDIA_IMAGE:
        return None
    try:
        return await asyncio.to_thread(read_image, Path(row.path), size)
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        log.warning("converting without the image %s: %s", row.path, exc)
        return None


async def _image_vector(
    session: AsyncSession, image_id: int, clip_model: str | None
) -> list[float] | None:
    """Return the image's SigLIP vector if it comes from ``clip_model``."""
    if clip_model is None:
        return None
    value = await session.scalar(
        select(ImageClipEmbedding.embedding).where(
            ImageClipEmbedding.image_id == image_id, ImageClipEmbedding.model_name == clip_model
        )
    )
    return None if value is None else [float(x) for x in value]


async def _examples(
    session: AsyncSession,
    image_id: int,
    own_hash: str,
    vector: list[float],
    clip_model: str,
    count: int,
    count_tokens: TokenCounter,
) -> list[str]:
    """Return up to ``count`` keyword prompts of well-rated images near ``vector``.

    Images of at least :data:`EXAMPLE_RATING` stars, not rejected or missing, with another
    prompt text; nearest by SigLIP first (``specs/prompt-konvertierung.md`` 6.3).
    """
    await prepare_scan(session, EXAMPLE_SCAN)
    rows = await session.execute(
        select(Prompt.effective, Prompt.effective_hash, Prompt.model)
        .select_from(ImageClipEmbedding)
        .join(CatalogImage, CatalogImage.id == ImageClipEmbedding.image_id)
        .join(PromptImage, PromptImage.image_id == CatalogImage.id)
        .join(Prompt, Prompt.id == PromptImage.prompt_id)
        .where(
            ImageClipEmbedding.model_name == clip_model,
            CatalogImage.id != image_id,
            CatalogImage.rating >= EXAMPLE_RATING,
            CatalogImage.rejected.is_(False),
            CatalogImage.missing.is_(False),
            Prompt.effective_hash != own_hash,
        )
        .order_by(ImageClipEmbedding.embedding.cosine_distance(vector))
        .limit(EXAMPLE_SCAN)
    )
    found: list[str] = []
    seen: set[str] = set()
    for text, text_hash, model in rows:
        if text_hash in seen:
            continue
        seen.add(text_hash)
        if (example := example_text(text, model, count_tokens)) is not None:
            found.append(example)
            if len(found) >= count:
                break
    return found


def _cosine(a: Sequence[float], b: Sequence[float]) -> float:
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return sum(x * y for x, y in zip(a, b, strict=True)) / norm if norm else 0.0


def _ranker(
    encode_texts: TextsEncoder, vector: list[float], loop: asyncio.AbstractEventLoop
) -> Ranker:
    """Judge texts against ``vector`` from the worker thread a conversion runs in."""

    async def encode(texts: Sequence[str]) -> list[list[float]]:
        return await encode_texts(texts)

    def rank(texts: Sequence[str]) -> Sequence[float] | None:
        try:
            vectors = asyncio.run_coroutine_threadsafe(encode(texts), loop).result()
        except (RuntimeError, OSError, ValueError) as exc:
            log.warning("candidates not judged by the image: %s", exc)
            return None
        return [_cosine(v, vector) for v in vectors]

    return rank


async def _source(session: AsyncSession, image_id: int) -> tuple[Prompt, SourcePrompt]:
    prompt = await session.scalar(
        select(Prompt)
        .join(PromptImage, PromptImage.prompt_id == Prompt.id)
        .where(PromptImage.image_id == image_id)
    )
    if prompt is None:
        raise NoPromptError(f"image {image_id} has no prompt")
    return prompt, SourcePrompt(
        text=prompt.effective,
        negative=prompt.negative,
        width=prompt.width,
        height=prompt.height,
        sampler=prompt.sampler,
        steps=prompt.steps,
        cfg_scale=prompt.cfg_scale,
        seed=prompt.seed,
        model=prompt.model,
    )


async def convert_image(
    session_factory: async_sessionmaker[AsyncSession],
    load_rewriter: RewriterLoader,
    targets: Sequence[Target],
    progress: ConversionProgress,
    cancel: CancelToken | None = None,
    count_tokens: TokenCounter = estimate_tokens,
    *,
    image_size: int | None = None,
    candidates: int = 1,
    encode_texts: TextsEncoder | None = None,
    clip_model: str | None = None,
    examples: int = 0,
) -> ConversionResult:
    """Convert the prompt of ``progress.image_id`` for ``targets`` and save each result.

    ``image_size``: show the model the image at this size (``None``: text only);
    ``candidates``: answers per target; ``encode_texts`` and ``clip_model``: judge them
    against the image's SigLIP vector of that model (without one, by the content kept);
    ``examples``: style examples for SDXL at most (they need the image vector too).
    Raises :class:`NoPromptError` before the model is loaded if there is nothing to convert;
    a target that fails keeps the proposals saved before it.
    """
    async with session_factory() as session:
        prompt, source = await _source(session, progress.image_id)
        rewriter: Captioner | None = None
        picture: Image.Image | None = None
        rank: Ranker | None = None
        shown: list[str] = []
        if any(needs_model(source, target) for target in targets):
            progress.phase = "loading"
            rewriter = await load_rewriter()
            if image_size is not None:
                picture = await _picture(session, progress.image_id, image_size)
            vector = await _image_vector(session, progress.image_id, clip_model)
            if encode_texts is not None and vector is not None:
                rank = _ranker(encode_texts, vector, asyncio.get_running_loop())
            sdxl = Target.SDXL in targets and needs_model(source, Target.SDXL)
            if sdxl and examples > 0 and vector is not None and clip_model is not None:
                shown = await _examples(
                    session,
                    progress.image_id,
                    prompt.effective_hash,
                    vector,
                    clip_model,
                    examples,
                    count_tokens,
                )
        progress.phase = "converting"
        for target in targets:
            if cancel is not None:
                cancel.check()
            conversion = await asyncio.to_thread(
                lambda target=target: convert_prompt(
                    source,
                    target,
                    rewriter,
                    count_tokens,
                    image=picture,
                    candidates=candidates,
                    rank=rank,
                    examples=shown,
                )
            )
            values = {
                "image_id": progress.image_id,
                "prompt_id": prompt.id,
                "target": str(target),
                "text": conversion.text,
                "negative": conversion.negative,
                "notes": conversion.notes,
                "model": rewriter.model_name if conversion.rewritten and rewriter else None,
                "details": details(conversion),
            }
            statement = insert(PromptSuggestion).values(**values)
            await session.execute(
                statement.on_conflict_do_update(
                    index_elements=["image_id", "target"],
                    set_={k: v for k, v in values.items() if k not in ("image_id", "target")}
                    | {"created_at": statement.excluded.created_at},
                )
            )
            await session.commit()
            progress.saved.append(str(target))
    progress.phase = "done"
    return ConversionResult(progress.image_id, list(progress.saved))
