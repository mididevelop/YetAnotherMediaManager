"""Which parts of its prompt an image shows (``specs/prompt-abdeckung.md``).

The analysis of the semantic search encodes the phrases of the prompts
(:func:`yamm.apps.prompt_manager.coverage.coverage_pieces`, technical ones left out) into
``prompt_phrase_embeddings``, one vector per phrase. For one image,
:func:`prompt_coverage` scores each phrase like the content tag suggestions do: the
z-score of its similarity with the image against a sample of the catalog
(:func:`~yamm.apps.semantic_search.tag_suggestions.content_matrix`). A z-score against
the catalog only tells how *special* a phrase is for the image (a woman in a catalog of
women stays near 0), so a phrase is only called

* **clear** from :data:`CLEAR_Z` on,
* **weaker** when the image shows it clearly less than the other images of its prompt
  text (robust z-score among them ≤ −:data:`WEAKER_Z`, its spread at least
  :data:`MIN_PEER_SPREAD`, from ``MIN_GROUP`` analysed images, as the prompt fit),
* and in a variant group ``{a|b}`` the alternative of the highest score is **chosen**
  when it leads the next one by :data:`VARIANT_MARGIN`, the others are **not chosen**;
  otherwise all are **unclear**.

Everything else is **neutral**; "missing" is never claimed. Nothing is changed.
"""

import asyncio
import time
from collections.abc import Awaitable, Callable, Iterable, Sequence
from dataclasses import dataclass
from enum import StrEnum
from itertools import batched
from statistics import median

from sqlalchemy import delete, exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.duplicate_finder.service import ScanProgress
from yamm.apps.prompt_manager.coverage import (
    Piece,
    PieceKind,
    coverage_pieces,
    coverage_text,
    judged,
    judged_phrases,
)
from yamm.apps.prompt_manager.models import Prompt, PromptImage
from yamm.apps.semantic_search.models import ImageClipEmbedding, PromptPhraseEmbedding
from yamm.apps.semantic_search.prompt_fit import MIN_GROUP
from yamm.apps.semantic_search.service import EncoderLoader
from yamm.apps.semantic_search.tag_suggestions import (
    MIN_BASELINE,
    baseline_vectors,
    content_matrix,
)
from yamm.apps.thumbnail_viewer.models import CatalogImage
from yamm.shared.jobs import CancelToken

#: phrases encoded together (and stored before the next batch)
PHRASE_BATCH = 64
#: z-score against the catalog from which a phrase is clearly seen
CLEAR_Z = 2.0
#: robust z-score among the images of the prompt text from which a phrase is weaker
WEAKER_Z = 2.0
#: smallest spread of a phrase's scores among the images of a prompt text (catalog z
#: units): a few alike images would otherwise make a tiny difference look large
MIN_PEER_SPREAD = 0.5
#: lead of the best alternative of a variant group over the next one
VARIANT_MARGIN = 1.0


class Verdict(StrEnum):
    """What the coverage says about a piece of the prompt."""

    CLEAR = "clear"
    WEAKER = "weaker"
    NEUTRAL = "neutral"
    CHOSEN = "chosen"
    NOT_CHOSEN = "not_chosen"
    UNCLEAR = "unclear"
    #: camera, lens or quality words
    TECHNICAL = "technical"
    #: a wildcard: its value is not known
    WILDCARD = "wildcard"


@dataclass(frozen=True, slots=True)
class ScoredPiece:
    """A piece of the prompt and what the image says about it."""

    piece: Piece
    verdict: Verdict
    #: z-score against the catalog (``None``: technical, wildcard or not analysed)
    z: float | None = None
    #: robust z-score among the images of the prompt text (from ``MIN_GROUP`` on)
    peer_z: float | None = None


@dataclass(frozen=True, slots=True)
class Coverage:
    """The coverage of an image's prompt."""

    #: the text the pieces point into (the prompt's main part, else all of it)
    text: str
    #: the image and every judged phrase are encoded and the catalog has a baseline
    analysed: bool
    #: analysed images of the prompt text (the image included)
    group: int
    pieces: list[ScoredPiece]


async def _wanted_phrases(session: AsyncSession) -> set[str]:
    """Return the judged phrases of every prompt text a catalog image uses."""
    rows = await session.execute(
        select(Prompt.core, Prompt.effective)
        .where(exists().where(PromptImage.prompt_id == Prompt.id))
        .distinct()
    )
    texts = [(core, effective) for core, effective in rows]
    # tens of thousands of texts take a while: not in the event loop
    return await asyncio.to_thread(_phrases_of, texts)


def _phrases_of(texts: Iterable[tuple[str, str]]) -> set[str]:
    """Return the judged phrases of these prompts (main part, whole text)."""
    wanted: set[str] = set()
    for core, effective in texts:
        wanted |= judged_phrases(coverage_text(core, effective))
    return wanted


async def encode_phrases(
    session: AsyncSession,
    load_encoder: EncoderLoader,
    model_name: str,
    *,
    progress: ScanProgress | None = None,
    cancel: CancelToken | None = None,
    checkpoint: Callable[[], Awaitable[None]] | None = None,
    pause: Callable[[], Awaitable[None]] | None = None,
) -> int:
    """Encode the prompt phrases without a vector of ``model_name``.

    Vectors of another model or of phrases no prompt uses any more are dropped first.
    Each batch is stored and followed by ``checkpoint`` (e.g. a commit); ``pause`` is
    awaited before the next one and may take its time (no transaction is open then if
    ``checkpoint`` commits). Returns the number of phrases encoded; ``load_encoder`` is
    only awaited when needed.
    """
    progress = progress if progress is not None else ScanProgress()
    progress.phase = "checking"
    wanted = await _wanted_phrases(session)
    rows = await session.execute(
        select(PromptPhraseEmbedding.phrase, PromptPhraseEmbedding.model_name)
    )
    stored: dict[str, str] = {phrase: model for phrase, model in rows}
    stale = [p for p, model in stored.items() if model != model_name or p not in wanted]
    for chunk in batched(stale, 1000, strict=False):
        await session.execute(
            delete(PromptPhraseEmbedding).where(PromptPhraseEmbedding.phrase.in_(chunk))
        )
    if checkpoint is not None:
        await checkpoint()
    todo = sorted(p for p in wanted if stored.get(p) != model_name)
    progress.total, progress.to_encode = len(wanted), len(todo)
    progress.reused = len(wanted) - len(todo)
    if not todo:
        return 0
    progress.phase = "loading"
    encoder = await load_encoder()
    done, spent = 0, 0.0
    for batch in batched(todo, PHRASE_BATCH, strict=False):
        if pause is not None:
            await pause()
        if cancel is not None:
            cancel.check()
        progress.phase = "encoding"
        started = time.monotonic()
        vectors = await asyncio.to_thread(encoder.encode_texts, list(batch))
        session.add_all(
            PromptPhraseEmbedding(phrase=p, embedding=v, model_name=model_name)
            for p, v in zip(batch, vectors, strict=True)
        )
        await session.flush()
        if checkpoint is not None:
            await checkpoint()
        done += len(batch)
        spent += time.monotonic() - started  # pauses do not count
        progress.encoded = done
        progress.eta_seconds = round((len(todo) - done) * spent / done, 1)
    return done


def peer_score(scores: Sequence[float]) -> float:
    """Return the robust z-score of the first of ``scores`` among all of them.

    Median and scaled median absolute deviation, the spread at least
    :data:`MIN_PEER_SPREAD`.
    """
    middle = median(scores)
    spread = 1.4826 * median(abs(v - middle) for v in scores)
    return (scores[0] - middle) / max(spread, MIN_PEER_SPREAD)


def judge(
    pieces: Sequence[Piece],
    z: Sequence[float | None],
    peer_z: Sequence[float | None],
) -> list[ScoredPiece]:
    """Return the verdict of each piece from its scores (see the module)."""
    verdicts: list[Verdict] = []
    for piece, score, peer in zip(pieces, z, peer_z, strict=True):
        if piece.kind == PieceKind.TECHNICAL:
            verdicts.append(Verdict.TECHNICAL)
        elif piece.kind == PieceKind.WILDCARD:
            verdicts.append(Verdict.WILDCARD)
        elif score is None:
            verdicts.append(Verdict.NEUTRAL)
        elif piece.kind == PieceKind.VARIANT:
            verdicts.append(Verdict.UNCLEAR)  # decided per group below
        elif score >= CLEAR_Z:
            verdicts.append(Verdict.CLEAR)
        elif peer is not None and peer <= -WEAKER_Z:
            verdicts.append(Verdict.WEAKER)
        else:
            verdicts.append(Verdict.NEUTRAL)
    groups: dict[int, list[int]] = {}
    for i, piece in enumerate(pieces):
        if piece.kind == PieceKind.VARIANT and piece.group is not None and z[i] is not None:
            groups.setdefault(piece.group, []).append(i)
    for members in groups.values():
        ranked = sorted(members, key=lambda i: z[i] or 0.0, reverse=True)
        if len(ranked) < 2:
            continue
        best, second = z[ranked[0]] or 0.0, z[ranked[1]] or 0.0
        if best - second >= VARIANT_MARGIN:
            for i in members:
                verdicts[i] = Verdict.CHOSEN if i == ranked[0] else Verdict.NOT_CHOSEN
    return [
        ScoredPiece(p, v, z[i], peer_z[i])
        for i, (p, v) in enumerate(zip(pieces, verdicts, strict=True))
    ]


async def prompt_coverage(session: AsyncSession, image_id: int, model_name: str) -> Coverage | None:
    """Return the coverage of the image's prompt; ``None`` when it has no prompt."""
    prompt = (
        await session.execute(
            select(Prompt.core, Prompt.effective, Prompt.effective_hash)
            .join(PromptImage, PromptImage.prompt_id == Prompt.id)
            .where(PromptImage.image_id == image_id)
        )
    ).first()
    if prompt is None:
        return None
    text = coverage_text(prompt.core, prompt.effective)
    pieces = coverage_pieces(text)
    scored = [i for i, p in enumerate(pieces) if judged(p)]
    phrases = sorted({pieces[i].phrase for i in scored})
    rows = await session.execute(
        select(PromptPhraseEmbedding.phrase, PromptPhraseEmbedding.embedding).where(
            PromptPhraseEmbedding.phrase.in_(phrases),
            PromptPhraseEmbedding.model_name == model_name,
        )
    )
    vectors = {phrase: list(vector) for phrase, vector in rows}
    # the image and the other present, analysed images of the same prompt text
    group = (
        await session.execute(
            select(ImageClipEmbedding.image_id, ImageClipEmbedding.embedding)
            .join(PromptImage, PromptImage.image_id == ImageClipEmbedding.image_id)
            .join(Prompt, Prompt.id == PromptImage.prompt_id)
            .join(CatalogImage, CatalogImage.id == ImageClipEmbedding.image_id)
            .where(
                Prompt.effective_hash == prompt.effective_hash,
                ImageClipEmbedding.model_name == model_name,
                CatalogImage.missing.is_(False) | (CatalogImage.id == image_id),
            )
        )
    ).all()
    own = next((list(v) for i, v in group if i == image_id), None)
    none: list[float | None] = [None] * len(pieces)
    baseline = await baseline_vectors(session, model_name) if own is not None else []
    if own is None or len(vectors) < len(phrases) or len(baseline) < MIN_BASELINE:
        return Coverage(text, False, len(group), judge(pieces, none, none))
    columns = {phrase: n for n, phrase in enumerate(phrases)}
    texts = [vectors[p] for p in phrases]
    others = [list(v) for i, v in group if i != image_id]
    matrix = content_matrix([own, *others], texts, baseline) if phrases else None
    z, peer_z = list(none), list(none)
    peers = None
    if matrix is not None and len(group) >= MIN_GROUP:
        peers = [peer_score(matrix[:, c].tolist()) for c in range(len(phrases))]
    for i in scored:
        column = columns[pieces[i].phrase]
        z[i] = float(matrix[0, column]) if matrix is not None else None
        peer_z[i] = peers[column] if peers is not None else None
    return Coverage(text, True, len(group), judge(pieces, z, peer_z))


@dataclass(frozen=True, slots=True)
class VariantGroup:
    """A variant group ``{a|b|…}`` of a prompt text."""

    #: the alternatives as written in the prompt
    alternatives: list[str]


@dataclass(frozen=True, slots=True)
class ImageVariants:
    """The alternatives an image of the prompt text shows."""

    image_id: int
    path: str
    rating: int
    rejected: bool
    #: per group the index of the alternative shown; ``None``: unclear or not analysed
    chosen: list[int | None]


@dataclass(frozen=True, slots=True)
class PromptVariants:
    """Which alternative of each variant group the images of a prompt text show."""

    groups: list[VariantGroup]
    #: every alternative is encoded and the catalog has a baseline
    analysed: bool
    images: list[ImageVariants]


def choose_alternatives(
    images: Sequence[Sequence[float]],
    variants: Sequence[Piece],
    vectors: dict[str, list[float]],
    baseline: Sequence[Sequence[float]],
) -> list[list[int | None]]:
    """Return per image and variant group the index of the alternative it shows.

    ``variants``: the variant pieces of one prompt text, ``vectors`` their phrase
    vectors; ``None`` where no alternative leads by :data:`VARIANT_MARGIN`.
    """
    numbers = sorted({p.group for p in variants if p.group is not None})
    phrases = sorted({p.phrase for p in variants})
    columns = {phrase: n for n, phrase in enumerate(phrases)}
    matrix = content_matrix(images, [vectors[p] for p in phrases], baseline)
    none: list[float | None] = [None] * len(variants)
    members = {g: [i for i, p in enumerate(variants) if p.group == g] for g in numbers}
    chosen: list[list[int | None]] = []
    for scores in matrix:
        z: list[float | None] = [float(scores[columns[p.phrase]]) for p in variants]
        verdicts = judge(variants, z, none)
        chosen.append(
            [
                next(
                    (n for n, i in enumerate(members[g]) if verdicts[i].verdict == Verdict.CHOSEN),
                    None,
                )
                for g in numbers
            ]
        )
    return chosen


async def prompt_variants(
    session: AsyncSession, effective_hash: str, model_name: str
) -> PromptVariants | None:
    """Return the variants the present images of a prompt text show; ``None``: unknown text.

    An image not analysed for the search gets ``None`` for every group.
    """
    prompt = (
        await session.execute(
            select(Prompt.core, Prompt.effective)
            .where(Prompt.effective_hash == effective_hash)
            .limit(1)
        )
    ).first()
    if prompt is None:
        return None
    text = coverage_text(prompt.core, prompt.effective)
    variants = [p for p in coverage_pieces(text) if p.kind == PieceKind.VARIANT]
    numbers = sorted({p.group for p in variants if p.group is not None})
    members = {g: [p for p in variants if p.group == g] for g in numbers}
    groups = [VariantGroup([text[p.start : p.end] for p in members[g]]) for g in numbers]
    rows = (
        await session.execute(
            select(
                CatalogImage.id,
                CatalogImage.path,
                CatalogImage.rating,
                CatalogImage.rejected,
                ImageClipEmbedding.embedding,
            )
            .join(PromptImage, PromptImage.image_id == CatalogImage.id)
            .join(Prompt, Prompt.id == PromptImage.prompt_id)
            .outerjoin(
                ImageClipEmbedding,
                (ImageClipEmbedding.image_id == CatalogImage.id)
                & (ImageClipEmbedding.model_name == model_name),
            )
            .where(Prompt.effective_hash == effective_hash, CatalogImage.missing.is_(False))
            .order_by(CatalogImage.path)
        )
    ).all()
    phrases = sorted({p.phrase for p in variants})
    found = await session.execute(
        select(PromptPhraseEmbedding.phrase, PromptPhraseEmbedding.embedding).where(
            PromptPhraseEmbedding.phrase.in_(phrases),
            PromptPhraseEmbedding.model_name == model_name,
        )
    )
    vectors = {phrase: list(vector) for phrase, vector in found}
    baseline = await baseline_vectors(session, model_name) if variants else []
    analysed = bool(variants) and len(vectors) == len(phrases) and len(baseline) >= MIN_BASELINE
    analysed_rows = [r for r in rows if r.embedding is not None] if analysed else []
    shown = (
        choose_alternatives([list(r.embedding) for r in analysed_rows], variants, vectors, baseline)
        if analysed_rows
        else []
    )
    chosen = {row.id: c for row, c in zip(analysed_rows, shown, strict=True)}
    return PromptVariants(
        groups,
        analysed,
        [
            ImageVariants(
                r.id, r.path, r.rating, r.rejected, chosen.get(r.id, [None] * len(numbers))
            )
            for r in rows
        ],
    )
