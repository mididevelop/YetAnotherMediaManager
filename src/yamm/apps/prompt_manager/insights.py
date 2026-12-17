"""What the prompts tell about the catalog: generator settings and phrases against ratings.

* :func:`generator_stats`: per model, sampler, steps and CFG scale the images made with
  it, how many are rated, their mean rating, the good ones (from :data:`GOOD_RATING`
  stars) and the rejected ones. Also the values the catalog filter offers.
* :func:`phrase_stats`: the phrases of the prompts (comma-separated parts, weights and
  brackets removed; long parts give their words) that occur clearly more often with good
  images than with rejected ones, and the other way round.

Only present images count (not missing ones); nothing is changed.
"""

import math
import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from sqlalchemy import Select, case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.prompt_manager.models import Prompt, PromptImage
from yamm.apps.thumbnail_viewer.models import CatalogImage

#: stars from which an image counts as good
GOOD_RATING = 4
#: images a phrase needs (good and rejected together) to be judged
MIN_PHRASE_IMAGES = 5
#: good and rejected images the phrase comparison needs at least
MIN_SIDE = 10
#: phrases per list
PHRASE_LIMIT = 30
#: parts of a prompt with more words are split into words
MAX_PHRASE_WORDS = 4
#: words of a long part shorter than this are left out
MIN_WORD = 4
#: how clearly a phrase must lean to one side (log of the ratio of its shares)
MIN_LEAN = math.log(1.5)

_LORA = re.compile(r"<\s*(lora|lyco|hypernet)\s*:\s*([^:>]+)(?::[^>]*)?>", re.IGNORECASE)
_WEIGHT = re.compile(r":\s*-?\d+(?:\.\d+)?\s*(?=[)\]>}]|$)")
_BRACKETS = re.compile(r"[()\[\]{}<>]")
_SPLIT = re.compile(r"[,\n;|]|\bBREAK\b|\.\s")
_SPACE = re.compile(r"\s+")
_WORD = re.compile(r"[a-z][a-z'-]+")
_STOP = frozenset(
    "a an and are as at be but by for from has have her his in into is it its of on or"
    " over she that the their them then there these they this to under very was with"
    " while who whose".split()
)


class Dimension(StrEnum):
    """A generator setting the statistics group by."""

    MODEL = "model"
    SAMPLER = "sampler"
    STEPS = "steps"
    CFG = "cfg"


_COLUMNS = {
    Dimension.MODEL: Prompt.model,
    Dimension.SAMPLER: Prompt.sampler,
    Dimension.STEPS: Prompt.steps,
    Dimension.CFG: Prompt.cfg_scale,
}


@dataclass(frozen=True, slots=True)
class SettingStats:
    """The images made with one value of a generator setting."""

    value: str | float
    images: int
    #: rated and not rejected
    rated: int
    #: mean stars of the rated ones (``None``: none rated)
    mean_rating: float | None
    #: from :data:`GOOD_RATING` stars, not rejected
    good: int
    rejected: int


@dataclass(frozen=True, slots=True)
class GeneratorStats:
    """Per generator setting its values, most images first."""

    settings: dict[Dimension, list[SettingStats]]
    #: images with a prompt (present)
    images: int


def _with_prompt() -> Select[Any]:
    """Present catalog images joined to their prompt."""
    return (
        select()
        .select_from(CatalogImage)
        .join(PromptImage, PromptImage.image_id == CatalogImage.id)
        .join(Prompt, Prompt.id == PromptImage.prompt_id)
        .where(CatalogImage.missing.is_(False))
    )


async def generator_stats(session: AsyncSession) -> GeneratorStats:
    """Return the statistics of every generator setting (see the module)."""
    rated = (CatalogImage.rating > 0) & CatalogImage.rejected.is_(False)
    good = (CatalogImage.rating >= GOOD_RATING) & CatalogImage.rejected.is_(False)
    settings: dict[Dimension, list[SettingStats]] = {}
    for dimension, column in _COLUMNS.items():
        rows = await session.execute(
            _with_prompt()
            .add_columns(
                column,
                func.count(),
                func.count().filter(rated),
                func.avg(case((rated, CatalogImage.rating))),
                func.count().filter(good),
                func.count().filter(CatalogImage.rejected.is_(True)),
            )
            .where(column.is_not(None))
            .group_by(column)
            .order_by(func.count().desc(), column)
        )
        settings[dimension] = [
            SettingStats(
                value if isinstance(value, str) else float(value),
                images,
                n_rated,
                float(mean) if mean is not None else None,
                n_good,
                n_rejected,
            )
            for value, images, n_rated, mean, n_good, n_rejected in rows
            if value != ""
        ]
    images = await session.scalar(_with_prompt().add_columns(func.count())) or 0
    return GeneratorStats(settings, images)


def clean_prompt(text: str) -> str:
    """Return a prompt without LoRA tags, weights and brackets (``(sky:1.2)`` → ``sky``)."""
    text = _LORA.sub(" ", text)
    text = _BRACKETS.sub(" ", _WEIGHT.sub("", text)).replace("\\", " ")
    return _SPACE.sub(" ", text).strip(" ,")


def prompt_phrases(text: str) -> set[str]:
    """Return the phrases of a prompt (see the module), lower case.

    LoRAs become ``lora:<name>``; parts of more than :data:`MAX_PHRASE_WORDS` words give
    their words of at least :data:`MIN_WORD` letters, stop words left out.
    """
    phrases = {f"lora:{m.group(2).strip().lower()}" for m in _LORA.finditer(text)}
    text = _LORA.sub(",", text)
    for part in _SPLIT.split(text):
        part = _BRACKETS.sub(" ", _WEIGHT.sub("", part)).replace("\\", " ").lower()
        part = _SPACE.sub(" ", part).strip(" .:-_'\"")
        if not part:
            continue
        words = part.split(" ")
        if len(words) <= MAX_PHRASE_WORDS:
            if any(c.isalpha() for c in part) and part not in _STOP:
                phrases.add(part)
        else:
            phrases.update(w for w in _WORD.findall(part) if len(w) >= MIN_WORD and w not in _STOP)
    return phrases


@dataclass(frozen=True, slots=True)
class PhraseStats:
    """How a phrase occurs with good and with rejected images."""

    phrase: str
    good: int
    rejected: int
    #: log of the ratio of its share among the good and among the rejected images
    #: (smoothed): above 0 it leans to the good ones
    lean: float


@dataclass(frozen=True, slots=True)
class Phrases:
    """Phrases that lean to good or to rejected images, clearest first."""

    #: good and rejected images with a prompt
    good: int
    rejected: int
    #: enough of both to compare (:data:`MIN_SIDE`)
    ready: bool
    favoured: list[PhraseStats]
    avoided: list[PhraseStats]


def lean_phrases(
    good: Iterable[set[str]], rejected: Iterable[set[str]], limit: int = PHRASE_LIMIT
) -> tuple[list[PhraseStats], list[PhraseStats]]:
    """Return the phrases leaning to the good and to the rejected prompts (no database)."""
    good_counts, rejected_counts = Counter[str](), Counter[str]()
    n_good = n_rejected = 0
    for phrases in good:
        good_counts.update(phrases)
        n_good += 1
    for phrases in rejected:
        rejected_counts.update(phrases)
        n_rejected += 1
    found: list[PhraseStats] = []
    for phrase in good_counts.keys() | rejected_counts.keys():
        g, r = good_counts[phrase], rejected_counts[phrase]
        if g + r < MIN_PHRASE_IMAGES:
            continue
        lean = math.log((g + 1) / (n_good + 2)) - math.log((r + 1) / (n_rejected + 2))
        if abs(lean) >= MIN_LEAN:
            found.append(PhraseStats(phrase, g, r, lean))
    favoured = sorted(
        (p for p in found if p.lean > 0), key=lambda p: (-p.lean * math.log1p(p.good), p.phrase)
    )
    avoided = sorted(
        (p for p in found if p.lean < 0), key=lambda p: (p.lean * math.log1p(p.rejected), p.phrase)
    )
    return favoured[:limit], avoided[:limit]


async def phrase_stats(session: AsyncSession) -> Phrases:
    """Return the phrases leaning to good or to rejected images (see the module)."""
    good = (CatalogImage.rating >= GOOD_RATING) & CatalogImage.rejected.is_(False)
    rows = await session.execute(
        _with_prompt()
        .add_columns(Prompt.effective, CatalogImage.rejected)
        .where(good | CatalogImage.rejected.is_(True))
    )
    cache: dict[str, set[str]] = {}
    good_sets: list[set[str]] = []
    rejected_sets: list[set[str]] = []
    for text, is_rejected in rows:
        phrases = cache.get(text)
        if phrases is None:
            phrases = cache[text] = prompt_phrases(text)
        (rejected_sets if is_rejected else good_sets).append(phrases)
    ready = len(good_sets) >= MIN_SIDE and len(rejected_sets) >= MIN_SIDE
    favoured, avoided = lean_phrases(good_sets, rejected_sets) if ready else ([], [])
    return Phrases(len(good_sets), len(rejected_sets), ready, favoured, avoided)
