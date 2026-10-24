"""Tag suggestions for catalog images from their SigLIP vectors.

Two sources, both relative to the catalog's own tags:

* **similar images**: the tags of the nearest analysed images that carry tags, weighted
  by their closeness (SQL only, no model). Learns the catalog's own tagging, including
  tags no picture shows (people, places, events).
* **content**: SigLIP compares the tag names with the image (zero-shot). Its raw
  probabilities are tiny for single words, so each tag's score is the z-score of its
  similarity against a sample of the catalog: a tag is suggested when the image matches
  it clearly better than the catalog's images usually do. Needs the model (numpy comes
  with it).

Darktable's automatic ``darktable|…`` tags are never suggested; tags the images already
have (or a sub-tag of) are left out, as is a tag whose sub-tag is suggested too.
"""

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass

from sqlalchemy import BigInteger, ColumnElement, cast, exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.darktable_manager.tags import INTERNAL_PREFIX
from yamm.apps.semantic_search.models import ImageClipEmbedding
from yamm.apps.semantic_search.search import nearest_images
from yamm.apps.thumbnail_viewer.models import (
    CatalogImage,
    CatalogImageTag,
    CatalogTag,
    CatalogTagClosure,
)

#: images whose tags are suggested together (the first ones of a bigger selection)
MAX_SOURCES = 20
#: tagged neighbours asked per image
NEIGHBOURS = 24
#: weighted share of the neighbours that must carry a tag
MIN_SHARE = 0.3
#: neighbours (over all images) that must carry a tag
MIN_VOTES = 2
#: how clearly a tag name must match the image (standard deviations above the catalog)
MIN_Z = 2.0
#: content suggestions at most (the best ones)
MAX_CONTENT = 5
#: catalog images compared with the tag names; with fewer analysed ones the content
#: scores would be noise
BASELINE_SAMPLE = 1000
MIN_BASELINE = 50
#: suggestions at most
LIMIT = 10

#: encodes tag names (e.g. :meth:`~yamm.apps.semantic_search.analysis.SemanticSearch.
#: encode_texts`); ``None`` when the model is not available
type TextEncoder = Callable[[Sequence[str]], Awaitable[list[list[float]] | None]]


@dataclass(frozen=True, slots=True)
class TagSuggestion:
    """A tag worth adding, with why."""

    id: int
    path: str
    #: weighted share of the similar tagged images that carry the tag (0..1)
    similar: float | None = None
    #: how clearly the tag name matches the image (z-score, see the module)
    content: float | None = None


@dataclass(frozen=True, slots=True)
class Suggestions:
    """Suggestions for a selection of catalog images."""

    tags: list[TagSuggestion]
    #: images the suggestions are made for (at most :data:`MAX_SOURCES`)
    images: int
    #: of those, images with a vector (the others contribute nothing)
    analysed: int
    #: whether the tag names were compared with the images (model loaded, catalog big
    #: enough)
    content: bool


@dataclass(frozen=True, slots=True)
class _Source:
    id: int
    path: str
    vector: list[float]


def _user_tags() -> ColumnElement[bool]:
    """Tags a user gives (not Darktable's automatic ones)."""
    return ~CatalogTag.path.startswith(INTERNAL_PREFIX) & (CatalogTag.path != "darktable")


async def _sources(
    session: AsyncSession, image_ids: Sequence[int], model_name: str
) -> list[_Source]:
    rows = await session.execute(
        select(CatalogImage.id, CatalogImage.path, ImageClipEmbedding.embedding)
        .join(ImageClipEmbedding, ImageClipEmbedding.image_id == CatalogImage.id)
        .where(CatalogImage.id.in_(image_ids), ImageClipEmbedding.model_name == model_name)
    )
    found = {image_id: _Source(image_id, path, list(vector)) for image_id, path, vector in rows}
    return [found[i] for i in image_ids if i in found]


async def _owned_by_all(session: AsyncSession, image_ids: Sequence[int]) -> set[int]:
    """Tags every image has, directly or through a sub-tag."""
    rows = await session.execute(
        select(CatalogImageTag.image_id, CatalogTagClosure.ancestor_id)
        .join(CatalogTagClosure, CatalogTagClosure.descendant_id == CatalogImageTag.tag_id)
        .where(CatalogImageTag.image_id.in_(image_ids))
        .distinct()
    )
    owned: dict[int, set[int]] = {i: set() for i in image_ids}
    for image_id, tag_id in rows:
        owned[image_id].add(tag_id)
    return set.intersection(*owned.values()) if owned else set()


async def _similar_shares(
    session: AsyncSession, sources: Sequence[_Source], model_name: str
) -> dict[int, float]:
    """Tag id -> weighted share of the nearest tagged images carrying it (mean of sources).

    Images of the same file (Darktable versions) do not count as neighbours.
    """
    shares: dict[int, float] = {}
    votes: dict[int, int] = {}
    for source in sources:
        tagged = (
            select(CatalogImageTag.image_id)
            .join(CatalogTag, CatalogTag.id == CatalogImageTag.tag_id)
            .where(CatalogImageTag.image_id == CatalogImage.id, _user_tags())
        )
        candidates = select(CatalogImage.id).where(CatalogImage.path != source.path, exists(tagged))
        found = await nearest_images(
            session, source.vector, model_name, candidates, limit=NEIGHBOURS
        )
        weights = {image.id: max(1.0 - distance, 0.0) for image, distance in found}
        total = sum(weights.values())
        if not total:
            continue
        rows = await session.execute(
            select(CatalogImageTag.image_id, CatalogImageTag.tag_id)
            .join(CatalogTag, CatalogTag.id == CatalogImageTag.tag_id)
            .where(CatalogImageTag.image_id.in_(weights), _user_tags())
            .distinct()
        )
        carried: dict[int, float] = {}
        for image_id, tag_id in rows:
            carried[tag_id] = carried.get(tag_id, 0.0) + weights[image_id]
            votes[tag_id] = votes.get(tag_id, 0) + 1
        for tag_id, weight in carried.items():
            shares[tag_id] = shares.get(tag_id, 0.0) + weight / total / len(sources)
    return {t: share for t, share in shares.items() if votes[t] >= MIN_VOTES}


async def baseline_vectors(session: AsyncSession, model_name: str) -> list[list[float]]:
    """Return up to :data:`BASELINE_SAMPLE` image vectors, a stable spread of the catalog."""
    spread = (cast(ImageClipEmbedding.image_id, BigInteger) * 2654435761) % 4294967291
    vectors = await session.scalars(
        select(ImageClipEmbedding.embedding)
        .where(ImageClipEmbedding.model_name == model_name)
        .order_by(spread)
        .limit(BASELINE_SAMPLE)
    )
    return [list(v) for v in vectors]


def content_scores(
    images: Sequence[Sequence[float]],
    texts: Sequence[Sequence[float]],
    baseline: Sequence[Sequence[float]],
) -> list[float]:
    """Return per text how clearly it matches ``images`` (mean z-score, see the module)."""
    import numpy as np

    text_matrix = np.asarray(texts, dtype=np.float32)
    usual = np.asarray(baseline, dtype=np.float32) @ text_matrix.T
    mean, spread = usual.mean(axis=0), usual.std(axis=0) + 1e-6
    scores = (np.asarray(images, dtype=np.float32) @ text_matrix.T - mean) / spread
    return scores.mean(axis=0).tolist()


def _without_ancestors(suggestions: list[TagSuggestion]) -> list[TagSuggestion]:
    """Drop a tag when one of its sub-tags is suggested (adding that implies it)."""
    paths = [s.path for s in suggestions]
    return [s for s in suggestions if not any(p.startswith(f"{s.path}|") for p in paths)]


async def suggest_tags(
    session: AsyncSession,
    image_ids: Sequence[int],
    model_name: str,
    encode_texts: TextEncoder | None = None,
) -> Suggestions:
    """Suggest tags for ``image_ids`` (the first :data:`MAX_SOURCES`), best first.

    ``encode_texts`` encodes tag names (``None``: no content suggestions, e.g. without
    the ``clip`` extra).
    """
    image_ids = list(dict.fromkeys(image_ids))[:MAX_SOURCES]
    sources = await _sources(session, image_ids, model_name)
    owned = await _owned_by_all(session, image_ids)
    tags = {
        tag_id: path
        for tag_id, path in await session.execute(
            select(CatalogTag.id, CatalogTag.path).where(_user_tags())
        )
        if tag_id not in owned
    }
    similar = {
        t: share
        for t, share in (await _similar_shares(session, sources, model_name)).items()
        if t in tags and share >= MIN_SHARE
    }

    content: dict[int, float] = {}
    compared = False
    if encode_texts is not None and sources and tags:
        baseline = await baseline_vectors(session, model_name)
        if len(baseline) >= MIN_BASELINE:
            ids = list(tags)
            texts = await encode_texts([tags[t].rsplit("|", 1)[-1] for t in ids])
            if texts is not None:
                scores = content_scores([s.vector for s in sources], texts, baseline)
                best = sorted(
                    ((z, t) for z, t in zip(scores, ids, strict=True) if z >= MIN_Z),
                    reverse=True,
                )
                content = {t: z for z, t in best[:MAX_CONTENT]}
                compared = True

    found = [
        TagSuggestion(t, tags[t], similar.get(t), content.get(t))
        for t in similar.keys() | content.keys()
    ]
    # the catalog's own tagging first (more reliable), then the clearest content matches
    found.sort(key=lambda s: (-(s.similar or 0.0), -(s.content or 0.0), s.path))
    return Suggestions(_without_ancestors(found)[:LIMIT], len(image_ids), len(sources), compared)
