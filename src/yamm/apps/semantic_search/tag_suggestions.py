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

* **vision-language model**: tags the captioner chose for the image (``tag_proposals``,
  see :mod:`yamm.apps.captioner.tagging`), also for images not analysed for the search.
* **prompt**: the tag's name or one of its synonyms occurs in the image's prompt
  (PostgreSQL full-text search over the prompt, English stems, phrases for several
  words); synonyms bridge a German tag and an English prompt (``Terrasse``: ``veranda``).
  Works for images not analysed for the search, too.
* **file name**: the tag's name or one of its synonyms is written in the image's file
  name (``tifa_lockhart_beach_012.jpg``: ``Tifa Lockhart``, ``beach``), as whole words,
  the longest name first; for catalog types with names in their paths (``name_tags``:
  Digital Art, Gemischt). Works for images not analysed for the search, too.

Darktable's automatic ``darktable|…`` tags are never suggested; tags the images already
have (or a sub-tag of) are left out, as is a tag whose sub-tag is suggested too.

:func:`suggest_tags` makes one list for a selection (the mean over its images),
:func:`suggest_tags_per_image` one list per image (tagging many images at once).
"""

import re
from collections.abc import Awaitable, Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from sqlalchemy import BigInteger, ColumnElement, bindparam, cast, exists, select, text, true
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased
from sqlalchemy.types import Integer

from yamm.apps.captioner.models import TagProposal
from yamm.apps.darktable_manager.tags import INTERNAL_PREFIX
from yamm.apps.name_tagger.matching import Key, key_of
from yamm.apps.prompt_manager.models import SEARCH_CONFIG
from yamm.apps.semantic_search.models import ImageClipEmbedding
from yamm.apps.thumbnail_viewer.models import (
    CatalogImage,
    CatalogImageTag,
    CatalogTag,
    CatalogTagClosure,
)
from yamm.shared.vector_search import prepare_scan

if TYPE_CHECKING:
    import numpy as np

#: images whose tags are suggested together (the first ones of a bigger selection)
MAX_SOURCES = 20
#: images per call of :func:`suggest_tags_per_image`
MAX_PER_IMAGE = 200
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
    #: the vision-language model chose the tag
    vlm: bool = False
    #: the word of the tag (its name or a synonym) found in the image's prompt
    prompt: str | None = None
    #: the words of the tag (its name or a synonym) found in the image's file name
    file: str | None = None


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
class ImageSuggestions:
    """Suggestions per catalog image."""

    #: analysed image id -> its suggestions, best first (images without a vector are
    #: missing)
    images: dict[int, list[TagSuggestion]]
    #: whether the tag names were compared with the images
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


async def _owned(session: AsyncSession, image_ids: Sequence[int]) -> dict[int, set[int]]:
    """Image id -> the tags it has, directly or through a sub-tag."""
    rows = await session.execute(
        select(CatalogImageTag.image_id, CatalogTagClosure.ancestor_id)
        .join(CatalogTagClosure, CatalogTagClosure.descendant_id == CatalogImageTag.tag_id)
        .where(CatalogImageTag.image_id.in_(image_ids))
        .distinct()
    )
    owned: dict[int, set[int]] = {i: set() for i in image_ids}
    for image_id, tag_id in rows:
        owned[image_id].add(tag_id)
    return owned


async def _user_tag_paths(session: AsyncSession) -> dict[int, str]:
    """Tag id -> path of every tag a user gives."""
    rows = await session.execute(select(CatalogTag.id, CatalogTag.path).where(_user_tags()))
    return {tag_id: path for tag_id, path in rows}


async def _neighbours(
    session: AsyncSession, sources: Sequence[_Source], model_name: str
) -> dict[int, dict[int, float]]:
    """Source id -> its nearest tagged images (id -> closeness ``1 - distance``).

    One query for all sources (a lateral index scan each). Images of the same file
    (Darktable versions) do not count as neighbours.
    """
    if not sources:
        return {}
    await prepare_scan(session, NEIGHBOURS)
    src = (
        select(
            CatalogImage.id.label("id"),
            CatalogImage.path.label("path"),
            ImageClipEmbedding.embedding.label("vector"),
        )
        .join(ImageClipEmbedding, ImageClipEmbedding.image_id == CatalogImage.id)
        .where(
            CatalogImage.id.in_([s.id for s in sources]),
            ImageClipEmbedding.model_name == model_name,
        )
        .subquery("src")
    )
    near_image, near_vector = aliased(CatalogImage), aliased(ImageClipEmbedding)
    tagged = (
        select(CatalogImageTag.image_id)
        .join(CatalogTag, CatalogTag.id == CatalogImageTag.tag_id)
        .where(CatalogImageTag.image_id == near_image.id, _user_tags())
    )
    distance = near_vector.embedding.cosine_distance(src.c.vector)
    near = (
        select(near_vector.image_id.label("image_id"), distance.label("distance"))
        .join(near_image, near_image.id == near_vector.image_id)
        .where(
            near_vector.model_name == model_name,
            near_image.path != src.c.path,
            exists(tagged),
        )
        .order_by(distance)
        .limit(NEIGHBOURS)
        .lateral("near")
    )
    rows = await session.execute(
        select(src.c.id, near.c.image_id, near.c.distance).select_from(src).join(near, true())
    )
    found: dict[int, dict[int, float]] = {s.id: {} for s in sources}
    for source_id, image_id, dist in rows:
        found[source_id][image_id] = max(1.0 - float(dist), 0.0)
    return found


async def _tags_of(session: AsyncSession, image_ids: Sequence[int]) -> dict[int, set[int]]:
    """Image id -> its user tags (direct assignments)."""
    rows = await session.execute(
        select(CatalogImageTag.image_id, CatalogImageTag.tag_id)
        .join(CatalogTag, CatalogTag.id == CatalogImageTag.tag_id)
        .where(CatalogImageTag.image_id.in_(image_ids), _user_tags())
        .distinct()
    )
    tags: dict[int, set[int]] = {}
    for image_id, tag_id in rows:
        tags.setdefault(image_id, set()).add(tag_id)
    return tags


def _shares(
    weights: Mapping[int, float], tags: Mapping[int, set[int]]
) -> tuple[dict[int, float], dict[int, int]]:
    """Tag id -> weighted share of the neighbours carrying it, and their number."""
    total = sum(weights.values())
    shares: dict[int, float] = {}
    votes: dict[int, int] = {}
    if not total:
        return shares, votes
    for image_id, weight in weights.items():
        for tag_id in tags.get(image_id, ()):
            shares[tag_id] = shares.get(tag_id, 0.0) + weight / total
            votes[tag_id] = votes.get(tag_id, 0) + 1
    return shares, votes


async def _similar_shares(
    session: AsyncSession, sources: Sequence[_Source], model_name: str
) -> dict[int, dict[int, float]]:
    """Source id -> tag id -> weighted share of its nearest tagged images carrying it.

    Only tags carried by at least :data:`MIN_VOTES` of the neighbours.
    """
    neighbours = await _neighbours(session, sources, model_name)
    tags = await _tags_of(session, list({i for near in neighbours.values() for i in near}))
    result: dict[int, dict[int, float]] = {}
    for source_id, weights in neighbours.items():
        shares, votes = _shares(weights, tags)
        result[source_id] = {t: share for t, share in shares.items() if votes[t] >= MIN_VOTES}
    return result


async def _mean_shares(
    session: AsyncSession, sources: Sequence[_Source], model_name: str
) -> dict[int, float]:
    """Tag id -> mean over the sources of its weighted share among their neighbours.

    Only tags carried by at least :data:`MIN_VOTES` neighbours over all sources.
    """
    neighbours = await _neighbours(session, sources, model_name)
    tags = await _tags_of(session, list({i for near in neighbours.values() for i in near}))
    shares: dict[int, float] = {}
    votes: dict[int, int] = {}
    for weights in neighbours.values():
        own, own_votes = _shares(weights, tags)
        for tag_id, share in own.items():
            shares[tag_id] = shares.get(tag_id, 0.0) + share / len(sources)
            votes[tag_id] = votes.get(tag_id, 0) + own_votes[tag_id]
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


def content_matrix(
    images: Sequence[Sequence[float]],
    texts: Sequence[Sequence[float]],
    baseline: Sequence[Sequence[float]],
) -> np.ndarray:
    """Return how clearly each text matches each image (z-scores, images x texts)."""
    import numpy as np

    text_matrix = np.asarray(texts, dtype=np.float32)
    usual = np.asarray(baseline, dtype=np.float32) @ text_matrix.T
    mean, spread = usual.mean(axis=0), usual.std(axis=0) + 1e-6
    return (np.asarray(images, dtype=np.float32) @ text_matrix.T - mean) / spread


def content_scores(
    images: Sequence[Sequence[float]],
    texts: Sequence[Sequence[float]],
    baseline: Sequence[Sequence[float]],
) -> list[float]:
    """Return per text how clearly it matches ``images`` (mean z-score, see the module)."""
    return content_matrix(images, texts, baseline).mean(axis=0).tolist()


async def _content(
    session: AsyncSession,
    sources: Sequence[_Source],
    tags: Mapping[int, str],
    model_name: str,
    encode_texts: TextEncoder | None,
) -> tuple[list[int], np.ndarray] | None:
    """Tag ids and their z-scores per source (sources x tags); ``None``: not compared.

    Not compared without the model, without sources or tags and while too few catalog
    images are analysed for a baseline.
    """
    if encode_texts is None or not sources or not tags:
        return None
    baseline = await baseline_vectors(session, model_name)
    if len(baseline) < MIN_BASELINE:
        return None
    ids = list(tags)
    texts = await encode_texts([tags[t].rsplit("|", 1)[-1] for t in ids])
    if texts is None:
        return None
    return ids, content_matrix([s.vector for s in sources], texts, baseline)


def _best_content(
    ids: Sequence[int], scores: Sequence[float], allowed: set[int]
) -> dict[int, float]:
    """Return the :data:`MAX_CONTENT` clearest matches from :data:`MIN_Z` on in ``allowed``."""
    best = sorted(
        ((float(z), t) for z, t in zip(scores, ids, strict=True) if z >= MIN_Z and t in allowed),
        reverse=True,
    )
    return {t: z for z, t in best[:MAX_CONTENT]}


def _without_ancestors(suggestions: list[TagSuggestion]) -> list[TagSuggestion]:
    """Drop a tag when one of its sub-tags is suggested (adding that implies it)."""
    paths = [s.path for s in suggestions]
    return [s for s in suggestions if not any(p.startswith(f"{s.path}|") for p in paths)]


async def _proposed(session: AsyncSession, image_ids: Sequence[int]) -> dict[int, set[int]]:
    """Image id -> the tags the vision-language model proposed for it."""
    rows = await session.execute(
        select(TagProposal.image_id, TagProposal.tag_id).where(TagProposal.image_id.in_(image_ids))
    )
    proposed: dict[int, set[int]] = {}
    for image_id, tag_id in rows:
        proposed.setdefault(image_id, set()).add(tag_id)
    return proposed


#: per catalog image the tags whose name or a synonym occurs in its prompt, with the
#: word found (stop words alone make no query); one row per image, tag and word
_PROMPT_MATCHES = text(
    f"""
    WITH words AS (
        SELECT t.id AS tag_id, w.word, w.n, phraseto_tsquery('{SEARCH_CONFIG}', w.word) AS query
        FROM catalog_tags t
        CROSS JOIN LATERAL unnest(array_prepend(t.name, t.synonyms))
            WITH ORDINALITY AS w(word, n)
        WHERE t.id = ANY(:tag_ids)
    )
    SELECT pi.image_id, words.tag_id, words.word
    FROM prompt_images pi
    JOIN prompts p ON p.id = pi.prompt_id
    JOIN words ON numnode(words.query) > 0 AND p.search @@ words.query
    WHERE pi.image_id = ANY(:image_ids)
    ORDER BY pi.image_id, words.tag_id, words.n
    """
).bindparams(
    bindparam("tag_ids", type_=ARRAY(Integer)), bindparam("image_ids", type_=ARRAY(Integer))
)


async def _in_prompts(
    session: AsyncSession, image_ids: Sequence[int], tag_ids: Collection[int]
) -> dict[int, dict[int, str]]:
    """Image id -> tag id -> the first word of the tag found in the image's prompt."""
    if not image_ids or not tag_ids:
        return {}
    rows = await session.execute(
        _PROMPT_MATCHES, {"tag_ids": list(tag_ids), "image_ids": list(image_ids)}
    )
    found: dict[int, dict[int, str]] = {}
    for image_id, tag_id, word in rows:
        found.setdefault(image_id, {}).setdefault(tag_id, word)
    return found


#: a lower-case letter followed by an upper-case one (``TifaLockhart``)
_CAMEL = re.compile(r"(?<=[a-z])(?=[A-Z])")
#: a number or hash glued to a word of at least three letters (``tifa01``, ``quinn6f42…``)
_GLUED_END = re.compile(r"(?<=[^\W\d_]{3})(?:\d+|(?=[0-9a-f]*\d)[0-9a-f]{8,})$")
#: single words shorter than this are no name to look for in file names
MIN_FILE_WORD = 3


def file_words(filename: str) -> Key:
    """Return the words of a file name without its extension, case-folded.

    Words glued together in camel case are split, a number or hash glued to a word is cut
    off (``TifaLockhart01`` → ``tifa lockhart``).
    """
    stem = filename.rsplit(".", 1)[0] if "." in filename else filename
    words = key_of(_CAMEL.sub(" ", stem))
    return tuple(w for word in words if (w := _GLUED_END.sub("", word)) and not w.isdigit())


def file_name_keys(names: Mapping[int, Sequence[str]]) -> dict[Key, set[int]]:
    """Return the words to look for in file names -> tag ids, from tag id -> its names."""
    keys: dict[Key, set[int]] = {}
    for tag_id, words in names.items():
        for word in words:
            key = key_of(word)
            if not key or (len(key) == 1 and (len(key[0]) < MIN_FILE_WORD or key[0].isdigit())):
                continue
            keys.setdefault(key, set()).add(tag_id)
    return keys


def in_file_name(filename: str, keys: Mapping[Key, set[int]]) -> dict[int, str]:
    """Return tag id -> the words of it found in ``filename``.

    Read from left to right, the longest name at each place wins (``rachel amber`` is
    not also ``rachel``).
    """
    words = file_words(filename)
    longest = max((len(k) for k in keys), default=0)
    found: dict[int, str] = {}
    i = 0
    while i < len(words):
        for n in range(min(longest, len(words) - i), 0, -1):
            tag_ids = keys.get(words[i : i + n])
            if tag_ids:
                for tag_id in tag_ids:
                    found.setdefault(tag_id, " ".join(words[i : i + n]))
                i += n
                break
        else:
            i += 1
    return found


async def _in_file_names(
    session: AsyncSession, image_ids: Sequence[int], tag_ids: Collection[int]
) -> dict[int, dict[int, str]]:
    """Image id -> tag id -> the words of the tag found in the image's file name."""
    if not image_ids or not tag_ids:
        return {}
    rows = await session.execute(
        select(CatalogTag.id, CatalogTag.name, CatalogTag.synonyms).where(
            CatalogTag.id.in_(list(tag_ids))
        )
    )
    keys = file_name_keys({t: [name, *(synonyms or ())] for t, name, synonyms in rows})
    if not keys:
        return {}
    files = await session.execute(
        select(CatalogImage.id, CatalogImage.filename).where(CatalogImage.id.in_(image_ids))
    )
    found: dict[int, dict[int, str]] = {}
    for image_id, filename in files:
        if matches := in_file_name(filename, keys):
            found[image_id] = matches
    return found


def _ranked(
    tags: Mapping[int, str],
    similar: Mapping[int, float],
    content: Mapping[int, float],
    vlm: Collection[int] = (),
    prompt: Mapping[int, str] | None = None,
    file: Mapping[int, str] | None = None,
) -> list[TagSuggestion]:
    """Merge the sources: own tagging, the file name, the prompt, the model, the content."""
    prompt = prompt or {}
    file = file or {}
    found = [
        TagSuggestion(
            t, tags[t], similar.get(t), content.get(t), t in vlm, prompt.get(t), file.get(t)
        )
        for t in similar.keys() | content.keys() | set(vlm) | prompt.keys() | file.keys()
    ]
    found.sort(
        key=lambda s: (
            -(s.similar or 0.0),
            s.file is None,
            s.prompt is None,
            not s.vlm,
            -(s.content or 0.0),
            s.path,
        )
    )
    return _without_ancestors(found)[:LIMIT]


async def suggest_tags(
    session: AsyncSession,
    image_ids: Sequence[int],
    model_name: str,
    encode_texts: TextEncoder | None = None,
    *,
    proposals: bool = True,
    file_names: bool = False,
) -> Suggestions:
    """Suggest tags for ``image_ids`` (the first :data:`MAX_SOURCES`), best first.

    ``encode_texts`` encodes tag names (``None``: no content suggestions, e.g. without
    the ``clip`` extra); ``proposals=False`` leaves out the vision-language model's tags
    (a catalog type without the captioner); ``file_names=True`` looks for the tags in
    the file names (a catalog type with names in its paths).
    """
    image_ids = list(dict.fromkeys(image_ids))[:MAX_SOURCES]
    sources = await _sources(session, image_ids, model_name)
    owned = await _owned(session, image_ids)
    by_all = set.intersection(*owned.values()) if owned else set()
    tags = {t: path for t, path in (await _user_tag_paths(session)).items() if t not in by_all}
    similar = {
        t: share
        for t, share in (await _mean_shares(session, sources, model_name)).items()
        if t in tags and share >= MIN_SHARE
    }
    content: dict[int, float] = {}
    compared = await _content(session, sources, tags, model_name, encode_texts)
    if compared is not None:
        ids, matrix = compared
        content = _best_content(ids, matrix.mean(axis=0).tolist(), set(tags))
    proposed = await _proposed(session, image_ids) if proposals else {}
    votes: dict[int, int] = {}
    for tag_ids in proposed.values():
        for tag_id in tag_ids & set(tags):
            votes[tag_id] = votes.get(tag_id, 0) + 1
    vlm = {t for t, count in votes.items() if count / len(image_ids) >= MIN_SHARE}
    words: dict[int, list[str]] = {}
    for matches in (await _in_prompts(session, image_ids, tags)).values():
        for tag_id, word in matches.items():
            words.setdefault(tag_id, []).append(word)
    prompt = {t: found[0] for t, found in words.items() if len(found) / len(image_ids) >= MIN_SHARE}
    named: dict[int, list[str]] = {}
    if file_names:
        for matches in (await _in_file_names(session, image_ids, tags)).values():
            for tag_id, word in matches.items():
                named.setdefault(tag_id, []).append(word)
    file = {t: found[0] for t, found in named.items() if len(found) / len(image_ids) >= MIN_SHARE}
    return Suggestions(
        _ranked(tags, similar, content, vlm, prompt, file),
        len(image_ids),
        len(sources),
        compared is not None,
    )


async def suggest_tags_per_image(
    session: AsyncSession,
    image_ids: Sequence[int],
    model_name: str,
    encode_texts: TextEncoder | None = None,
    *,
    proposals: bool = True,
    file_names: bool = False,
) -> ImageSuggestions:
    """Suggest tags for each of ``image_ids`` (at most :data:`MAX_PER_IMAGE`) on its own.

    Like :func:`suggest_tags` for a single image, for many images at once: one query for
    the neighbours of all, the tag names encoded once.
    """
    image_ids = list(dict.fromkeys(image_ids))
    if len(image_ids) > MAX_PER_IMAGE:
        raise ValueError(f"at most {MAX_PER_IMAGE} images at once")
    sources = await _sources(session, image_ids, model_name)
    owned = await _owned(session, [s.id for s in sources])
    tags = await _user_tag_paths(session)
    similar = await _similar_shares(session, sources, model_name)
    compared = await _content(session, sources, tags, model_name, encode_texts)
    proposed = await _proposed(session, image_ids) if proposals else {}
    in_prompts = await _in_prompts(session, image_ids, tags)
    in_files = await _in_file_names(session, image_ids, tags) if file_names else {}
    analysed = {s.id for s in sources}
    unanalysed = [
        i
        for i in image_ids
        if (i in proposed or i in in_prompts or i in in_files) and i not in analysed
    ]
    owned |= await _owned(session, unanalysed)
    result: dict[int, list[TagSuggestion]] = {}
    for image_id in unanalysed:
        allowed = set(tags) - owned[image_id]
        vlm = proposed.get(image_id, set()) & allowed
        prompt = {t: w for t, w in in_prompts.get(image_id, {}).items() if t in allowed}
        file = {t: w for t, w in in_files.get(image_id, {}).items() if t in allowed}
        if vlm or prompt or file:
            result[image_id] = _ranked(tags, {}, {}, vlm, prompt, file)
    for row, source in enumerate(sources):
        allowed = set(tags) - owned[source.id]
        shares = {
            t: share
            for t, share in similar[source.id].items()
            if t in allowed and share >= MIN_SHARE
        }
        content: dict[int, float] = {}
        if compared is not None:
            ids, matrix = compared
            content = _best_content(ids, matrix[row].tolist(), allowed)
        prompt = {t: w for t, w in in_prompts.get(source.id, {}).items() if t in allowed}
        file = {t: w for t, w in in_files.get(source.id, {}).items() if t in allowed}
        result[source.id] = _ranked(
            tags, shares, content, proposed.get(source.id, set()) & allowed, prompt, file
        )
    return ImageSuggestions(result, compared is not None)
