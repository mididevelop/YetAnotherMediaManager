"""The prompt fit of images whose prompt has variant groups (``specs/prompt-abdeckung.md``).

A sidecar keeps the template of a prompt with variant groups ``{a|b}``, not the
alternatives drawn, so its vector (``prompt_clip_embeddings``) holds every alternative
and, with several groups, often more than the 64 tokens SigLIP reads. Such an image fits
its prompt poorly although it shows one alternative of each group as asked.

Its fit therefore compares it with the text it was most likely made from: every group
replaced by the alternative the image shows (chosen as on the prompt card,
:func:`~yamm.apps.semantic_search.coverage.choose_alternatives`), a group without a clear
choice left out (:func:`~yamm.apps.prompt_manager.coverage.realise`). The analysis of the
semantic search encodes these texts into ``prompt_variant_embeddings``, keyed by a hash
of the text (images showing the same alternatives share one). An image whose text is not
encoded yet keeps the fit of the template.
"""

import asyncio
import hashlib
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from itertools import batched

from sqlalchemy import delete, exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.duplicate_finder.service import ScanProgress
from yamm.apps.prompt_manager.coverage import (
    Piece,
    PieceKind,
    coverage_pieces,
    coverage_text,
    realise,
)
from yamm.apps.prompt_manager.insights import clean_prompt
from yamm.apps.prompt_manager.models import Prompt, PromptImage
from yamm.apps.semantic_search.coverage import choose_alternatives
from yamm.apps.semantic_search.models import (
    ImageClipEmbedding,
    PromptPhraseEmbedding,
    PromptVariantEmbedding,
)
from yamm.apps.semantic_search.service import EncoderLoader
from yamm.apps.semantic_search.tag_suggestions import MIN_BASELINE, baseline_vectors
from yamm.apps.thumbnail_viewer.models import CatalogImage
from yamm.shared.jobs import CancelToken

#: texts encoded together (and stored before the next batch)
TEXT_BATCH = 64


@dataclass(frozen=True, slots=True)
class VariantImage:
    """An image of a prompt with variant groups and the text it was most likely made from."""

    image_id: int
    #: the image's SigLIP vector
    vector: list[float]
    #: the template with the alternatives the image shows, cleaned as the prompt fit does
    text: str


def text_key(text: str) -> str:
    """Return the key of a realised text in ``prompt_variant_embeddings``."""
    return hashlib.sha256(text.encode()).hexdigest()


def realised_text(text: str, variants: list[Piece], chosen: list[int | None]) -> str:
    """Return the cleaned text for an image's choice (per group the index or ``None``).

    ``variants``: the variant pieces of ``text``; ``chosen`` follows the group numbers in
    their order, as :func:`choose_alternatives` gives it.
    """
    numbers = sorted({p.group for p in variants if p.group is not None})
    shown: dict[int, Piece] = {}
    for group, index in zip(numbers, chosen, strict=True):
        if index is not None:
            shown[group] = [p for p in variants if p.group == group][index]
    return clean_prompt(realise(text, shown)) or "image"


async def variant_images(session: AsyncSession, model_name: str) -> list[VariantImage]:
    """Return the present, analysed images whose prompt has variant groups, with their text.

    Empty while the catalog has no baseline; a prompt text whose alternatives are not all
    encoded is left out.
    """
    rows = (
        await session.execute(
            select(Prompt.effective_hash, Prompt.core, Prompt.effective)
            .where(
                Prompt.effective.contains("|"),
                exists().where(PromptImage.prompt_id == Prompt.id),
            )
            .distinct()
        )
    ).all()
    texts: dict[str, tuple[str, list[Piece]]] = {}
    for effective_hash, core, effective in rows:
        text = coverage_text(core, effective)
        variants = [p for p in coverage_pieces(text) if p.kind == PieceKind.VARIANT]
        if variants:
            texts[effective_hash] = (text, variants)
    if not texts:
        return []
    baseline = await baseline_vectors(session, model_name)
    if len(baseline) < MIN_BASELINE:
        return []
    phrases = sorted({p.phrase for _, variants in texts.values() for p in variants})
    vectors: dict[str, list[float]] = {}
    for chunk in batched(phrases, 1000, strict=False):
        found = await session.execute(
            select(PromptPhraseEmbedding.phrase, PromptPhraseEmbedding.embedding).where(
                PromptPhraseEmbedding.phrase.in_(chunk),
                PromptPhraseEmbedding.model_name == model_name,
            )
        )
        vectors.update((phrase, list(vector)) for phrase, vector in found)
    images = (
        await session.execute(
            select(Prompt.effective_hash, ImageClipEmbedding.image_id, ImageClipEmbedding.embedding)
            .join(PromptImage, PromptImage.prompt_id == Prompt.id)
            .join(ImageClipEmbedding, ImageClipEmbedding.image_id == PromptImage.image_id)
            .join(CatalogImage, CatalogImage.id == PromptImage.image_id)
            .where(
                Prompt.effective_hash.in_(list(texts)),
                ImageClipEmbedding.model_name == model_name,
                CatalogImage.missing.is_(False),
            )
            .order_by(ImageClipEmbedding.image_id)
        )
    ).all()
    by_text: dict[str, list[tuple[int, list[float]]]] = {}
    for effective_hash, image_id, vector in images:
        by_text.setdefault(effective_hash, []).append((image_id, list(vector)))
    found_images: list[VariantImage] = []
    for effective_hash, members in by_text.items():
        text, variants = texts[effective_hash]
        if any(p.phrase not in vectors for p in variants):
            continue
        chosen = choose_alternatives([v for _, v in members], variants, vectors, baseline)
        found_images.extend(
            VariantImage(image_id, vector, realised_text(text, variants, choice))
            for (image_id, vector), choice in zip(members, chosen, strict=True)
        )
    return found_images


async def encode_variant_texts(
    session: AsyncSession,
    load_encoder: EncoderLoader,
    model_name: str,
    *,
    progress: ScanProgress | None = None,
    cancel: CancelToken | None = None,
    checkpoint: Callable[[], Awaitable[None]] | None = None,
    pause: Callable[[], Awaitable[None]] | None = None,
) -> int:
    """Encode the realised texts of images with variant groups not yet encoded.

    Run after the images and the prompt phrases are encoded (the choice needs both).
    Vectors of another model or of texts no image shows any more are dropped first.
    ``progress`` starts anew (phase ``variants``): it may hold the counts of an earlier
    step. Each batch is stored and followed by ``checkpoint``; ``pause`` is awaited before
    the next one. Returns the number of texts encoded; ``load_encoder`` is only awaited
    when needed.
    """
    progress = progress if progress is not None else ScanProgress()
    progress.phase, progress.eta_seconds = "variants", None
    progress.total = progress.reused = progress.to_encode = progress.encoded = 0
    wanted = {text_key(i.text): i.text for i in await variant_images(session, model_name)}
    rows = await session.execute(
        select(PromptVariantEmbedding.text_hash, PromptVariantEmbedding.model_name)
    )
    stored: dict[str, str] = {key: model for key, model in rows}
    stale = [k for k, model in stored.items() if model != model_name or k not in wanted]
    for chunk in batched(stale, 1000, strict=False):
        await session.execute(
            delete(PromptVariantEmbedding).where(PromptVariantEmbedding.text_hash.in_(chunk))
        )
    todo = sorted(k for k in wanted if stored.get(k) != model_name)
    progress.total, progress.to_encode = len(wanted), len(todo)
    progress.reused = len(wanted) - len(todo)
    if not todo:
        return 0
    if checkpoint is not None:
        await checkpoint()
    encoder = await load_encoder()
    done, spent = 0, 0.0
    for batch in batched(todo, TEXT_BATCH, strict=False):
        if pause is not None:
            await pause()
        if cancel is not None:
            cancel.check()
        progress.phase = "variants"
        started = time.monotonic()
        vectors = await asyncio.to_thread(encoder.encode_texts, [wanted[k] for k in batch])
        session.add_all(
            PromptVariantEmbedding(text_hash=k, embedding=v, model_name=model_name)
            for k, v in zip(batch, vectors, strict=True)
        )
        await session.flush()
        if checkpoint is not None:
            await checkpoint()
        done += len(batch)
        spent += time.monotonic() - started  # pauses do not count
        progress.encoded = done
        progress.eta_seconds = round((len(todo) - done) * spent / done, 1)
    return done


async def variant_fits(session: AsyncSession, model_name: str) -> dict[int, float]:
    """Return per image with variant groups its fit with the text it shows (cosine).

    Images whose text is not encoded yet are left out (they keep the template's fit).
    """
    import numpy as np

    images = await variant_images(session, model_name)
    keys = sorted({text_key(i.text) for i in images})
    vectors: dict[str, list[float]] = {}
    for chunk in batched(keys, 1000, strict=False):
        found = await session.execute(
            select(PromptVariantEmbedding.text_hash, PromptVariantEmbedding.embedding).where(
                PromptVariantEmbedding.text_hash.in_(chunk),
                PromptVariantEmbedding.model_name == model_name,
            )
        )
        vectors.update((key, list(vector)) for key, vector in found)
    fits: dict[int, float] = {}
    for image in images:
        text = vectors.get(text_key(image.text))
        if text is None:
            continue
        a = np.asarray(image.vector, dtype=np.float32)
        b = np.asarray(text, dtype=np.float32)
        fits[image.image_id] = float(a @ b / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-12))
    return fits
