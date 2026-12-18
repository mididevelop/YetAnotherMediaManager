"""Prompt families of the catalog and the files of prompt texts (``specs/prompt-familien.md``).

The grouping itself is :mod:`yamm.apps.prompt_manager.families` (no database); this reads
the prompt texts with images and their ratings. Only present images count.
"""

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass, field

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.prompt_manager.coverage import coverage_text
from yamm.apps.prompt_manager.families import Change, changes, find_families, prompt_words
from yamm.apps.prompt_manager.models import Prompt, PromptImage
from yamm.apps.prompt_manager.queries import sample_images
from yamm.apps.thumbnail_viewer.models import CatalogImage

#: files handed to the catalog at most
FILE_LIMIT = 5000


@dataclass(slots=True)
class FamilyMember:
    """A prompt text of a family."""

    effective_hash: str
    text: str
    images: int
    #: rated (from one star) and not rejected
    rated: int
    rating_sum: int
    rejected: int
    #: how it differs from the reference (empty for the reference)
    changes: list[Change] = field(default_factory=list)
    sample_image_ids: list[int] = field(default_factory=list)

    @property
    def mean_rating(self) -> float | None:
        """Mean stars of the rated, not rejected images."""
        return self.rating_sum / self.rated if self.rated else None


@dataclass(frozen=True, slots=True)
class Family:
    """Prompt texts differing in a few places; the first is the reference."""

    members: list[FamilyMember]

    @property
    def images(self) -> int:
        """Images of all its texts."""
        return sum(m.images for m in self.members)


@dataclass(frozen=True, slots=True)
class FamilyPage:
    """A page of the families, the most images first."""

    total: int
    #: prompt texts with images compared
    texts: int
    families: list[Family]


async def prompt_families(session: AsyncSession, offset: int = 0, limit: int = 20) -> FamilyPage:
    """Return a page of the prompt families (see the module)."""
    rated = (CatalogImage.rating > 0) & CatalogImage.rejected.is_(False)
    rows = (
        await session.execute(
            select(
                Prompt.effective_hash,
                func.min(Prompt.core),
                func.min(Prompt.effective),
                func.count(func.distinct(CatalogImage.id)),
                func.count(func.distinct(case((rated, CatalogImage.id)))),
                func.coalesce(func.sum(case((rated, CatalogImage.rating), else_=0)), 0),
                func.count(func.distinct(case((CatalogImage.rejected, CatalogImage.id)))),
            )
            .join(PromptImage, PromptImage.prompt_id == Prompt.id)
            .join(CatalogImage, CatalogImage.id == PromptImage.image_id)
            .where(CatalogImage.missing.is_(False))
            .group_by(Prompt.effective_hash)
            .order_by(Prompt.effective_hash)
        )
    ).all()
    members: dict[str, FamilyMember] = {}
    words: dict[str, list[str]] = {}
    for text_hash, core, effective, images, rated_count, rating_sum, rejected in rows:
        text = coverage_text(core, effective)
        members[text_hash] = FamilyMember(
            text_hash, text, images, rated_count, int(rating_sum), rejected
        )
        words[text_hash] = prompt_words(text)
    found = await asyncio.to_thread(find_families, words)
    families: list[Family] = []
    for keys in found:
        reference = max(keys, key=lambda k: (members[k].images, -len(words[k]), k))
        ordered = [
            reference,
            *sorted((k for k in keys if k != reference), key=lambda k: (-members[k].images, k)),
        ]
        for key in ordered[1:]:
            members[key].changes = changes(words[reference], words[key])
        families.append(Family([members[k] for k in ordered]))
    families.sort(key=lambda f: (-f.images, -len(f.members), f.members[0].effective_hash))
    page = families[offset : offset + limit]
    samples = await sample_images(session, [m.effective_hash for f in page for m in f.members])
    for family in page:
        for member in family.members:
            member.sample_image_ids = samples.get(member.effective_hash, [])
    return FamilyPage(total=len(families), texts=len(rows), families=page)


async def prompt_files(session: AsyncSession, hashes: Sequence[str]) -> list[str]:
    """Return the files of the present images of these prompt texts (at most FILE_LIMIT)."""
    paths = await session.scalars(
        select(CatalogImage.path)
        .join(PromptImage, PromptImage.image_id == CatalogImage.id)
        .join(Prompt, Prompt.id == PromptImage.prompt_id)
        .where(Prompt.effective_hash.in_(hashes), CatalogImage.missing.is_(False))
        .distinct()
        .order_by(CatalogImage.path)
        .limit(FILE_LIMIT)
    )
    return list(paths)
