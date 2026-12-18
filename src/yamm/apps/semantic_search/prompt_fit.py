"""How well catalog images fit their prompt, from SigLIP vectors of images and prompts.

The analysis of the semantic search also encodes the prompt texts (their main part,
LoRA tags, weights and brackets removed; SigLIP reads the first 64 tokens) into
``prompt_clip_embeddings``, one vector per text (``effective_hash``). An image's *fit* is
the cosine similarity of its vector and its prompt's.

Raw similarities of long prompts are small and differ from prompt to prompt, so an image
is judged against the other images of its prompt text (a robust z-score from median and
median absolute deviation) when the text has :data:`MIN_GROUP` analysed images, otherwise
against all images with a prompt. An image fits poorly from :data:`MIN_Z` below; an image
alone with its prompt text is never listed (a long prompt alone scores low, nothing to
compare it with). Nothing is changed: the poor ones are only listed (to look at, rate
or reject). An image whose prompt has variant groups ``{a|b}`` is compared with the
alternatives it shows instead of the template (``variant_fit``).
"""

import asyncio
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from itertools import batched
from statistics import median

from sqlalchemy import delete, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.prompt_manager.insights import clean_prompt
from yamm.apps.prompt_manager.models import Prompt, PromptImage
from yamm.apps.semantic_search.models import ImageClipEmbedding, PromptClipEmbedding
from yamm.apps.semantic_search.service import EncoderLoader
from yamm.apps.thumbnail_viewer.models import CatalogImage
from yamm.shared.jobs import CancelToken

#: prompt texts encoded together (and stored before the next batch)
PROMPT_BATCH = 64
#: analysed images a prompt text needs to judge its images against each other
MIN_GROUP = 4
#: robust z-score below which an image fits its prompt poorly
MIN_Z = 2.5
#: poor fits listed at most
LIMIT = 500


def prompt_text(core: str, effective: str) -> str:
    """Return the text encoded for a prompt: its main part, cleaned (see the module)."""
    return clean_prompt(core) or clean_prompt(effective)


async def encode_prompts(
    session: AsyncSession,
    load_encoder: EncoderLoader,
    model_name: str,
    *,
    cancel: CancelToken | None = None,
    checkpoint: Callable[[], Awaitable[None]] | None = None,
) -> int:
    """Encode the prompt texts of catalog images without a vector of ``model_name``.

    Vectors of another model or of texts no longer read are dropped first. Returns the
    number of texts encoded; ``load_encoder`` is only awaited when there is one.
    """
    await session.execute(
        delete(PromptClipEmbedding).where(
            or_(
                PromptClipEmbedding.model_name != model_name,
                ~exists().where(Prompt.effective_hash == PromptClipEmbedding.effective_hash),
            )
        )
    )
    rows = (
        await session.execute(
            select(Prompt.effective_hash, func.min(Prompt.core), func.min(Prompt.effective))
            .where(
                exists().where(PromptImage.prompt_id == Prompt.id),
                ~exists().where(PromptClipEmbedding.effective_hash == Prompt.effective_hash),
            )
            .group_by(Prompt.effective_hash)
            .order_by(Prompt.effective_hash)
        )
    ).all()
    if not rows:
        return 0
    encoder = await load_encoder()
    done = 0
    for batch in batched(rows, PROMPT_BATCH, strict=False):
        if cancel is not None:
            cancel.check()
        texts = [prompt_text(core, effective) or "image" for _, core, effective in batch]
        vectors = await asyncio.to_thread(encoder.encode_texts, texts)
        session.add_all(
            PromptClipEmbedding(effective_hash=h, embedding=v, model_name=model_name)
            for (h, _, _), v in zip(batch, vectors, strict=True)
        )
        await session.flush()
        if checkpoint is not None:
            await checkpoint()
        done += len(batch)
    return done


@dataclass(frozen=True, slots=True)
class PoorFit:
    """An image that fits its prompt clearly worse than usual."""

    image_id: int
    path: str
    #: cosine similarity of image and prompt
    fit: float
    #: robust z-score against its prompt's images (or all images), negative
    z: float
    #: analysed images of its prompt text (it is judged against them from MIN_GROUP on)
    group: int


@dataclass(frozen=True, slots=True)
class PromptFit:
    """How well the catalog's images fit their prompts."""

    #: present images with a prompt whose image and prompt are both encoded
    images: int
    #: present images with a prompt still to analyse (image or prompt text)
    missing: int
    #: poor fits, worst first (rejected images and images alone with their prompt text
    #: left out), at most :data:`LIMIT`
    poor: list[PoorFit]
    poor_total: int


def robust_z(values: list[float]) -> list[float]:
    """Return each value's robust z-score (median, scaled median absolute deviation)."""
    if not values:
        return []
    middle = median(values)
    spread = 1.4826 * median(abs(v - middle) for v in values) + 1e-6
    return [(v - middle) / spread for v in values]


async def prompt_fit(
    session: AsyncSession, model_name: str, variant_fits: Mapping[int, float] | None = None
) -> PromptFit:
    """Return the images fitting their prompt poorly (see the module).

    ``variant_fits``: per image the fit with the alternatives it shows
    (:func:`~yamm.apps.semantic_search.variant_fit.variant_fits`), used in place of the
    fit with the template.
    """
    variant_fits = variant_fits or {}
    distance = ImageClipEmbedding.embedding.cosine_distance(PromptClipEmbedding.embedding)
    with_prompt = (
        select(func.count())
        .select_from(CatalogImage)
        .join(PromptImage, PromptImage.image_id == CatalogImage.id)
        .where(CatalogImage.missing.is_(False))
    )
    total = await session.scalar(with_prompt) or 0
    rows = (
        await session.execute(
            select(
                CatalogImage.id,
                CatalogImage.path,
                CatalogImage.rejected,
                Prompt.effective_hash,
                1.0 - distance,
            )
            .join(PromptImage, PromptImage.image_id == CatalogImage.id)
            .join(Prompt, Prompt.id == PromptImage.prompt_id)
            .join(ImageClipEmbedding, ImageClipEmbedding.image_id == CatalogImage.id)
            .join(
                PromptClipEmbedding,
                PromptClipEmbedding.effective_hash == Prompt.effective_hash,
            )
            .where(
                CatalogImage.missing.is_(False),
                ImageClipEmbedding.model_name == model_name,
                PromptClipEmbedding.model_name == model_name,
            )
        )
    ).all()
    fits = [variant_fits.get(row[0], float(row[4])) for row in rows]
    overall = robust_z(fits)
    groups: dict[str, list[int]] = {}
    for index, row in enumerate(rows):
        groups.setdefault(row[3], []).append(index)
    z = list(overall)
    size = [0] * len(rows)
    for members in groups.values():
        for i in members:
            size[i] = len(members)
        if len(members) >= MIN_GROUP:
            for i, value in zip(members, robust_z([fits[i] for i in members]), strict=True):
                z[i] = value
    poor = sorted(
        (
            PoorFit(row[0], row[1], fits[i], z[i], size[i])
            for i, row in enumerate(rows)
            if z[i] <= -MIN_Z and size[i] > 1 and not row[2]
        ),
        key=lambda p: (p.z, p.path),
    )
    return PromptFit(len(rows), total - len(rows), poor[:LIMIT], len(poor))
