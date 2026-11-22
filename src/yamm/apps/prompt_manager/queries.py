"""Read and mark prompts: grouped search, details, favorites, prompts of images.

The search groups prompts by their effective text (``effective_hash``): many images are
generated from the same prompt with different seeds, and duplicated sidecars carry the
same text. Full-text search uses PostgreSQL's ``websearch_to_tsquery`` (words, "quoted
phrases", ``or``, ``-excluded``); typographic quotes (``„…“``, ``“…”``, ``«…»``) mark
phrases as well. A searched word or phrase that is the name or a synonym of a catalog
tag also finds the tag's other words (``Terrasse`` finds ``veranda``, see
:func:`matches_text`).
"""

import re
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum

from sqlalchemy import (
    ColumnElement,
    Text,
    cast,
    delete,
    func,
    literal,
    or_,
    select,
    true,
    union_all,
)
from sqlalchemy.dialects.postgresql import REGCONFIG, TSQUERY, insert
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.prompt_manager.models import (
    SEARCH_CONFIG,
    Prompt,
    PromptFavorite,
    PromptImage,
    PromptSuggestion,
)
from yamm.apps.thumbnail_viewer.models import CatalogTag

#: images per group returned for the preview
SAMPLE_IMAGES = 4

#: double quotes from keyboards, word processors and copied text; ``websearch_to_tsquery``
#: knows only ``"`` and would search the words of such a "phrase" one by one
_QUOTES = str.maketrans(dict.fromkeys("„“”‟«»〝〞〟＂″", '"'))


class PromptOrder(StrEnum):
    """Orders of the prompt list."""

    NEWEST = "newest"
    IMAGES = "images"


def normalize_query(query: str) -> str:
    """Turn every kind of double quote into ``"``, so a quoted phrase stays one term."""
    return query.translate(_QUOTES)


#: a "quoted phrase" or a bare word of a web-style query
_TERM = re.compile(r'"([^"]*)"?|([^\s"]+)')
#: punctuation around a bare word that is not part of it
_PUNCTUATION = ",.;:!?()[]{}"
#: search terms looked up among the tags at most
MAX_TERMS = 10


def search_terms(query: str) -> list[tuple[str, str, str]]:
    """Split ``query`` around each positive term: ``(before, term, after)``.

    A term is a bare word or a quoted phrase (without its quotes); excluded terms
    (``-word``, ``-"phrase"``) and ``or`` are no terms.
    """
    terms: list[tuple[str, str, str]] = []
    for match in _TERM.finditer(query):
        start, end = match.span()
        if match.group(1) is not None:
            term = match.group(1).strip()
        else:
            word = match.group(2)
            term = word.strip(_PUNCTUATION)
            if not term or term.startswith("-") or term.lower() == "or":
                continue
            start += word.index(term)
            end = start + len(term)
        if not term or query[:start].endswith("-"):
            continue
        terms.append((query[:start], term, query[end:]))
    return terms[:MAX_TERMS]


def _expanded_tsquery(query: str) -> ColumnElement[str]:
    """Return the tsquery of ``query``, ORed with a variant per tag word of each term.

    A term that is the name or a synonym of a tag (ignoring case) is replaced by each of
    the tag's words in turn (one term at a time). One uncorrelated subquery: PostgreSQL
    computes it once, the full-text index stays usable.
    """
    config = cast(SEARCH_CONFIG, REGCONFIG)
    variants = [select(func.websearch_to_tsquery(config, query).label("q"))]
    for before, term, after in search_terms(query):
        owners = (
            select(CatalogTag.name, CatalogTag.synonyms)
            .where(
                or_(
                    func.lower(CatalogTag.name) == term.lower(),
                    literal(term).ilike(func.any(CatalogTag.synonyms)),
                )
            )
            .subquery("owners")
        )
        words = (
            func.unnest(func.array_prepend(owners.c.name, owners.c.synonyms))
            .table_valued("word")
            .render_derived()
        )
        variant = literal(f'{before}"') + words.c.word + literal(f'"{after}')
        variants.append(
            select(func.websearch_to_tsquery(config, variant).label("q"))
            .select_from(owners)
            .join(words, true())
        )
    if len(variants) == 1:
        return func.websearch_to_tsquery(config, query)
    found = union_all(*variants).subquery("variants")
    combined = func.string_agg(literal("(") + cast(found.c.q, Text) + literal(")"), " | ")
    return select(cast(combined, TSQUERY)).where(func.numnode(found.c.q) > 0).scalar_subquery()


def matches_text(query: str) -> ColumnElement[bool]:
    """Condition: the prompt's full-text vector matches the web-style ``query``.

    Tag synonyms widen it: a term that names a tag or is one of its synonyms matches
    each of the tag's words too (``Terrasse`` also finds ``veranda`` and ``terrace``).
    """
    return Prompt.search.op("@@")(_expanded_tsquery(normalize_query(query)))


@dataclass(frozen=True, slots=True)
class PromptGroup:
    """All prompts sharing one effective text, represented by the oldest of them."""

    prompt: Prompt
    files: int
    images: int
    favorite: bool
    sample_image_ids: list[int] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class PromptPage:
    """One page of prompt groups plus the total number of groups."""

    total: int
    groups: list[PromptGroup]


@dataclass(frozen=True, slots=True)
class PromptDetail:
    """One prompt with the numbers of its text group."""

    prompt: Prompt
    favorite: bool
    #: sidecars and linked images with the same effective text
    files: int
    images: int


async def search_prompts(
    session: AsyncSession,
    query: str | None = None,
    *,
    favorites: bool = False,
    linked: bool | None = None,
    order: PromptOrder = PromptOrder.NEWEST,
    limit: int = 50,
    offset: int = 0,
) -> PromptPage:
    """Return one page of prompt groups matching the criteria."""
    image_count = func.count(PromptImage.image_id)
    grouped = (
        select(
            Prompt.effective_hash,
            func.min(Prompt.id).label("first_id"),
            func.count(func.distinct(Prompt.id)).label("files"),
            image_count.label("images"),
            func.max(Prompt.generated_at).label("latest"),
            func.max(Prompt.id).label("last_id"),
        )
        .outerjoin(PromptImage, PromptImage.prompt_id == Prompt.id)
        .group_by(Prompt.effective_hash)
    )
    if query and query.strip():
        grouped = grouped.where(matches_text(query.strip()))
    if favorites:
        grouped = grouped.where(Prompt.effective_hash.in_(select(PromptFavorite.effective_hash)))
    if linked is True:
        grouped = grouped.having(image_count > 0)
    elif linked is False:
        grouped = grouped.having(image_count == 0)

    sub = grouped.subquery()
    total = await session.scalar(select(func.count()).select_from(sub)) or 0
    ordering = (
        (sub.c.images.desc(), sub.c.latest.desc().nulls_last(), sub.c.last_id.desc())
        if order is PromptOrder.IMAGES
        else (sub.c.latest.desc().nulls_last(), sub.c.last_id.desc())
    )
    rows = (
        await session.execute(
            select(sub.c.effective_hash, sub.c.first_id, sub.c.files, sub.c.images)
            .order_by(*ordering)
            .limit(limit)
            .offset(offset)
        )
    ).all()
    if not rows:
        return PromptPage(total=total, groups=[])

    hashes = [r.effective_hash for r in rows]
    first = select(Prompt).where(Prompt.id.in_([r.first_id for r in rows]))
    prompts = {p.id: p for p in await session.scalars(first)}
    favorite = await favorite_hashes(session, hashes)
    samples = await _sample_images(session, hashes)
    return PromptPage(
        total=total,
        groups=[
            PromptGroup(
                prompt=prompts[r.first_id],
                files=r.files,
                images=r.images,
                favorite=r.effective_hash in favorite,
                sample_image_ids=samples.get(r.effective_hash, []),
            )
            for r in rows
        ],
    )


async def _sample_images(session: AsyncSession, hashes: Sequence[str]) -> dict[str, list[int]]:
    """Up to :data:`SAMPLE_IMAGES` linked image ids per effective hash."""
    numbered = (
        select(
            Prompt.effective_hash,
            PromptImage.image_id,
            func.row_number()
            .over(partition_by=Prompt.effective_hash, order_by=PromptImage.image_id)
            .label("n"),
        )
        .join(PromptImage, PromptImage.prompt_id == Prompt.id)
        .where(Prompt.effective_hash.in_(hashes))
        .subquery()
    )
    rows = await session.execute(
        select(numbered.c.effective_hash, numbered.c.image_id)
        .where(numbered.c.n <= SAMPLE_IMAGES)
        .order_by(numbered.c.effective_hash, numbered.c.n)
    )
    samples: dict[str, list[int]] = defaultdict(list)
    for effective_hash, image_id in rows:
        samples[effective_hash].append(image_id)
    return samples


async def favorite_hashes(session: AsyncSession, hashes: Sequence[str]) -> set[str]:
    """Return those of ``hashes`` that are favorites."""
    if not hashes:
        return set()
    rows = await session.scalars(
        select(PromptFavorite.effective_hash).where(PromptFavorite.effective_hash.in_(hashes))
    )
    return set(rows)


async def prompt_detail(session: AsyncSession, prompt_id: int) -> PromptDetail | None:
    """Return one prompt with favorite flag and the size of its text group."""
    prompt = await session.get(Prompt, prompt_id)
    if prompt is None:
        return None
    same = select(Prompt.id).where(Prompt.effective_hash == prompt.effective_hash)
    files = await session.scalar(select(func.count()).select_from(same.subquery())) or 0
    images = await session.scalar(select(func.count()).where(PromptImage.prompt_id.in_(same))) or 0
    favorite = prompt.effective_hash in await favorite_hashes(session, [prompt.effective_hash])
    return PromptDetail(prompt=prompt, favorite=favorite, files=files, images=images)


async def set_favorite(session: AsyncSession, effective_hash: str, favorite: bool) -> bool:
    """Mark or unmark the prompt text ``effective_hash``; ``False`` if it is unknown."""
    known = await session.scalar(
        select(Prompt.id).where(Prompt.effective_hash == effective_hash).limit(1)
    )
    if known is None:
        return False
    if favorite:
        await session.execute(
            insert(PromptFavorite).values(effective_hash=effective_hash).on_conflict_do_nothing()
        )
    else:
        await session.execute(
            delete(PromptFavorite).where(PromptFavorite.effective_hash == effective_hash)
        )
    await session.commit()
    return True


async def prompt_ids_of_images(session: AsyncSession, image_ids: Sequence[int]) -> dict[int, int]:
    """Return ``image id → prompt id`` for those of ``image_ids`` that have a prompt."""
    if not image_ids:
        return {}
    rows = await session.execute(
        select(PromptImage.image_id, PromptImage.prompt_id).where(
            PromptImage.image_id.in_(list(image_ids))
        )
    )
    return {image_id: prompt_id for image_id, prompt_id in rows}


async def suggestion_targets_of_images(
    session: AsyncSession, image_ids: Sequence[int]
) -> dict[int, list[str]]:
    """Return ``image id → targets`` of the converted prompts (``sdxl``, …) beside images."""
    if not image_ids:
        return {}
    rows = await session.execute(
        select(PromptSuggestion.image_id, PromptSuggestion.target)
        .where(PromptSuggestion.image_id.in_(list(image_ids)))
        .order_by(PromptSuggestion.image_id, PromptSuggestion.target)
    )
    result: dict[int, list[str]] = {}
    for image_id, target in rows:
        result.setdefault(image_id, []).append(target)
    return result


async def prompts_of_images(session: AsyncSession, image_ids: Sequence[int]) -> dict[int, Prompt]:
    """Return ``image id → prompt`` for those of ``image_ids`` that have a prompt."""
    result: dict[int, Prompt] = {}
    ids = list(image_ids)
    for start in range(0, len(ids), 5000):
        rows = await session.execute(
            select(PromptImage.image_id, Prompt)
            .join(Prompt, Prompt.id == PromptImage.prompt_id)
            .where(PromptImage.image_id.in_(ids[start : start + 5000]))
        )
        result |= {image_id: prompt for image_id, prompt in rows}
    return result


def _unlinked() -> ColumnElement[bool]:
    return ~select(PromptImage.image_id).where(PromptImage.prompt_id == Prompt.id).exists()


async def prompt_stats(session: AsyncSession) -> tuple[int, int, int, int]:
    """Return (sidecar files, distinct texts, images with a prompt, prompts without image)."""
    files, texts = (
        await session.execute(
            select(func.count(Prompt.id), func.count(func.distinct(Prompt.effective_hash)))
        )
    ).one()
    images = await session.scalar(select(func.count()).select_from(PromptImage)) or 0
    unlinked = await session.scalar(select(func.count(Prompt.id)).where(_unlinked())) or 0
    return files, texts, images, unlinked


@dataclass(frozen=True, slots=True)
class UnlinkedPrompt:
    """A sidecar no catalog image is linked to."""

    id: int
    source_path: str
    folder: str
    key: str


async def unlinked_prompts(
    session: AsyncSession, *, limit: int, offset: int
) -> tuple[int, list[UnlinkedPrompt]]:
    """Return the number of prompts without image and one page of them (by path)."""
    total = await session.scalar(select(func.count(Prompt.id)).where(_unlinked())) or 0
    rows = await session.execute(
        select(Prompt.id, Prompt.source_path, Prompt.folder, Prompt.key)
        .where(_unlinked())
        .order_by(Prompt.source_path)
        .limit(limit)
        .offset(offset)
    )
    return total, [UnlinkedPrompt(*row) for row in rows]
