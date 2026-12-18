"""The prompt coverage of the whole catalog (``specs/prompt-abdeckung.md``, stage 3).

* **Effect of a phrase**: how much more the images whose prompt has the phrase show it
  than the images whose prompt has not: the difference of the mean similarities of both
  groups with the phrase, in standard deviations over all analysed images with a prompt.
  A phrase every image shows anyway (``woman`` in a catalog of women) or that the model
  ignores has no effect; so does a quality word like ``sharp focus``. Judged for phrases
  of at least :data:`MIN_TEXTS` prompt texts with :data:`MIN_SIDE` images on both sides.
  Prompt texts of one template share many phrases, so an effect is a correlation: a
  strong one may belong to a phrase that always comes with another.
* **Variants and ratings**: the alternatives of the variant groups ``{a|b}`` over all
  prompt texts (by phrase), each with the images showing it (chosen as on the prompt
  card), their mean stars, good and rejected ones.

Only present images count; nothing is changed.
"""

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass, field
from itertools import batched

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.prompt_manager.coverage import Piece, PieceKind, coverage_pieces, coverage_text
from yamm.apps.prompt_manager.insights import GOOD_RATING
from yamm.apps.prompt_manager.models import Prompt, PromptImage
from yamm.apps.semantic_search.coverage import choose_alternatives
from yamm.apps.semantic_search.models import ImageClipEmbedding, PromptPhraseEmbedding
from yamm.apps.semantic_search.tag_suggestions import MIN_BASELINE, baseline_vectors
from yamm.apps.thumbnail_viewer.models import CatalogImage

#: prompt texts a phrase needs to have its effect judged
MIN_TEXTS = 3
#: images a phrase needs with it and without it
MIN_SIDE = 5
#: effect (standard deviations) below which a phrase makes no visible difference
NO_EFFECT = 0.5
#: phrases per list
LIST_LIMIT = 30
#: alternatives listed at most (the most used first)
ALTERNATIVE_LIMIT = 100
#: files of an alternative handed to the catalog at most
PATH_LIMIT = 1000
#: phrases compared with all images at once
COLUMN_BATCH = 256


@dataclass(frozen=True, slots=True)
class PhraseEffect:
    """How much more the images of a phrase's prompts show it than the others."""

    phrase: str
    #: difference of the mean similarities, in standard deviations
    effect: float
    #: images whose prompt has the phrase
    images: int
    #: prompt texts with the phrase
    texts: int


@dataclass(slots=True)
class AlternativeStats:
    """An alternative of the variant groups and the images showing it."""

    phrase: str
    images: int = 0
    #: rated (from one star) and not rejected
    rated: int = 0
    rating_sum: int = 0
    good: int = 0
    rejected: int = 0
    paths: list[str] = field(default_factory=list)

    @property
    def mean_rating(self) -> float | None:
        """Mean stars of the rated, not rejected images."""
        return self.rating_sum / self.rated if self.rated else None


@dataclass(frozen=True, slots=True)
class CoverageReport:
    """The prompt coverage of the catalog."""

    #: present images with a prompt and an analysis
    images: int
    #: present images with a prompt still to analyse
    missing_images: int
    #: phrases (judged or alternatives) still to encode
    missing_phrases: int
    #: phrases whose effect was judged
    judged: int
    #: phrases without a visible difference, weakest first
    weakest: list[PhraseEffect]
    #: phrases of the clearest difference, strongest first
    strongest: list[PhraseEffect]
    #: alternatives with at least one image, the most used first
    alternatives: list[AlternativeStats]
    #: images whose alternative of a group is unclear (per image and group)
    unclear: int


@dataclass(frozen=True, slots=True)
class _Row:
    image_id: int
    path: str
    rating: int
    rejected: bool
    text_hash: str


def phrase_effects(
    images: Sequence[Sequence[float]],
    phrases: Sequence[str],
    vectors: Sequence[Sequence[float]],
    rows_with: Sequence[Sequence[int]],
    texts: Sequence[int],
) -> list[PhraseEffect]:
    """Return the effect of each phrase that has :data:`MIN_SIDE` images on both sides.

    ``rows_with[j]``: the indexes of the images whose prompt has phrase ``j``.
    """
    import numpy as np

    matrix = np.asarray(images, dtype=np.float32)
    total = len(matrix)
    effects: list[PhraseEffect] = []
    for batch in batched(range(len(phrases)), COLUMN_BATCH, strict=False):
        columns = list(batch)
        scores = matrix @ np.asarray([vectors[j] for j in columns], dtype=np.float32).T
        spread = scores.std(axis=0) + 1e-6
        sums = scores.sum(axis=0)
        for k, j in enumerate(columns):
            with_ = np.asarray(rows_with[j], dtype=np.intp)
            if len(with_) < MIN_SIDE or total - len(with_) < MIN_SIDE:
                continue
            inside = scores[with_, k].sum()
            mean_with = inside / len(with_)
            mean_without = (sums[k] - inside) / (total - len(with_))
            effect = float((mean_with - mean_without) / spread[k])
            effects.append(PhraseEffect(phrases[j], effect, len(with_), texts[j]))
    return effects


async def coverage_report(session: AsyncSession, model_name: str) -> CoverageReport:
    """Return the prompt coverage of the catalog (see the module)."""
    total = (
        await session.scalar(
            select(func.count())
            .select_from(CatalogImage)
            .join(PromptImage, PromptImage.image_id == CatalogImage.id)
            .where(CatalogImage.missing.is_(False))
        )
        or 0
    )
    result = await session.execute(
        select(
            CatalogImage.id,
            CatalogImage.path,
            CatalogImage.rating,
            CatalogImage.rejected,
            Prompt.effective_hash,
            Prompt.core,
            Prompt.effective,
            ImageClipEmbedding.embedding,
        )
        .join(PromptImage, PromptImage.image_id == CatalogImage.id)
        .join(Prompt, Prompt.id == PromptImage.prompt_id)
        .join(ImageClipEmbedding, ImageClipEmbedding.image_id == CatalogImage.id)
        .where(CatalogImage.missing.is_(False), ImageClipEmbedding.model_name == model_name)
        .order_by(CatalogImage.path)
    )
    rows: list[_Row] = []
    images: list[list[float]] = []
    pieces: dict[str, list[Piece]] = {}
    for image_id, path, rating, rejected, text_hash, core, effective, vector in result:
        rows.append(_Row(image_id, path, rating, rejected, text_hash))
        images.append(list(vector))
        if text_hash not in pieces:
            pieces[text_hash] = coverage_pieces(coverage_text(core, effective))
    rows_of: dict[str, list[int]] = {}
    for n, row in enumerate(rows):
        rows_of.setdefault(row.text_hash, []).append(n)
    texts_of: dict[str, set[str]] = {}
    for text_hash, text_pieces in pieces.items():
        for piece in text_pieces:
            if piece.kind == PieceKind.PHRASE:
                texts_of.setdefault(piece.phrase, set()).add(text_hash)
    candidates = sorted(p for p, hashes in texts_of.items() if len(hashes) >= MIN_TEXTS)
    alternatives = {p.phrase for ps in pieces.values() for p in ps if p.kind == PieceKind.VARIANT}
    wanted = sorted(set(candidates) | alternatives)
    vectors: dict[str, list[float]] = {}
    for chunk in batched(wanted, 1000, strict=False):
        found = await session.execute(
            select(PromptPhraseEmbedding.phrase, PromptPhraseEmbedding.embedding).where(
                PromptPhraseEmbedding.phrase.in_(chunk),
                PromptPhraseEmbedding.model_name == model_name,
            )
        )
        vectors.update((phrase, list(vector)) for phrase, vector in found)
    judged = [p for p in candidates if p in vectors]
    effects = (
        await asyncio.to_thread(
            phrase_effects,
            images,
            judged,
            [vectors[p] for p in judged],
            [sorted(n for h in texts_of[p] for n in rows_of.get(h, [])) for p in judged],
            [len(texts_of[p]) for p in judged],
        )
        if images and judged
        else []
    )
    weakest = sorted((e for e in effects if e.effect < NO_EFFECT), key=lambda e: e.effect)
    strongest = sorted(
        (e for e in effects if e.effect >= NO_EFFECT), key=lambda e: e.effect, reverse=True
    )
    stats, unclear = await _variants(session, model_name, rows, images, rows_of, pieces, vectors)
    return CoverageReport(
        images=len(rows),
        missing_images=total - len(rows),
        missing_phrases=len(wanted) - len(vectors),
        judged=len(effects),
        weakest=weakest[:LIST_LIMIT],
        strongest=strongest[:LIST_LIMIT],
        alternatives=stats,
        unclear=unclear,
    )


async def _variants(
    session: AsyncSession,
    model_name: str,
    rows: list[_Row],
    images: list[list[float]],
    rows_of: dict[str, list[int]],
    pieces: dict[str, list[Piece]],
    vectors: dict[str, list[float]],
) -> tuple[list[AlternativeStats], int]:
    """Return the alternatives of all variant groups with their images, and the unclear."""
    with_variants = {
        h: [p for p in ps if p.kind == PieceKind.VARIANT]
        for h, ps in pieces.items()
        if any(p.kind == PieceKind.VARIANT for p in ps)
    }
    if not with_variants:
        return [], 0
    baseline = await baseline_vectors(session, model_name)
    if len(baseline) < MIN_BASELINE:
        return [], 0
    stats: dict[str, AlternativeStats] = {}
    unclear = 0
    for text_hash, variants in with_variants.items():
        if any(p.phrase not in vectors for p in variants):
            continue
        members = rows_of[text_hash]
        numbers = sorted({p.group for p in variants if p.group is not None})
        groups = [[p for p in variants if p.group == g] for g in numbers]
        chosen = choose_alternatives([images[n] for n in members], variants, vectors, baseline)
        for n, shown in zip(members, chosen, strict=True):
            row = rows[n]
            for group, index in zip(groups, shown, strict=True):
                if index is None:
                    unclear += 1
                    continue
                piece = group[index]
                entry = stats.setdefault(piece.phrase, AlternativeStats(piece.phrase))
                entry.images += 1
                if len(entry.paths) < PATH_LIMIT:
                    entry.paths.append(row.path)
                if row.rejected:
                    entry.rejected += 1
                elif row.rating > 0:
                    entry.rated += 1
                    entry.rating_sum += row.rating
                    entry.good += row.rating >= GOOD_RATING
    ranked = sorted(stats.values(), key=lambda s: (-s.images, s.phrase))
    return ranked[:ALTERNATIVE_LIMIT], unclear
