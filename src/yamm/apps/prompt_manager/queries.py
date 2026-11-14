"""Read and mark prompts: grouped search, details, favorites, prompts of images.

The search groups prompts by their effective text (``effective_hash``): many images are
generated from the same prompt with different seeds, and duplicated sidecars carry the
same text. Full-text search uses PostgreSQL's ``websearch_to_tsquery`` (words, "quoted
phrases", ``or``, ``-excluded``); typographic quotes (``„…“``, ``“…”``, ``«…»``) mark
phrases as well.
"""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum

from sqlalchemy import ColumnElement, cast, delete, func, select
from sqlalchemy.dialects.postgresql import REGCONFIG, insert
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.prompt_manager.models import SEARCH_CONFIG, Prompt, PromptFavorite, PromptImage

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


def matches_text(query: str) -> ColumnElement[bool]:
    """Condition: the prompt's full-text vector matches the web-style ``query``."""
    tsquery = func.websearch_to_tsquery(cast(SEARCH_CONFIG, REGCONFIG), normalize_query(query))
    return Prompt.search.op("@@")(tsquery)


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
