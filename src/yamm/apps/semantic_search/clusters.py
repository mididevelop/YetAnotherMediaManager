"""Topics: clusters of catalog images with alike content, from their SigLIP vectors.

Spherical k-means (numpy) on the unit vectors groups the analysed images; clusters of
fewer than :data:`MIN_SIZE` images are dropped. A cluster is named after the tags most of
its images share (``Thema N`` if there are none) and shown with the image nearest to its
centre. Rebuilding replaces all clusters; nothing else is changed. New images join only
the next rebuild. A catalog filter can narrow the images that are grouped (only untagged
ones, from a rating on); without one all but the rejected and missing images are.
A name given by hand (:func:`rename_cluster`) survives a rebuild: the new cluster sharing at
least :data:`KEEP_OVERLAP` of its images with the renamed one (of the bigger of both) takes
it over. A topic's images can be given a tag (:func:`tag_cluster`), which keeps the grouping
beyond the next rebuild.
"""

import asyncio
from collections import Counter
from dataclasses import dataclass, replace
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import delete, func, literal, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.darktable_manager.tags import INTERNAL_PREFIX
from yamm.apps.semantic_search.models import ImageClipEmbedding, ImageCluster, ImageClusterMember
from yamm.apps.thumbnail_viewer.catalog import ImageFilter, image_id_query
from yamm.apps.thumbnail_viewer.models import (
    SOURCE_USER,
    CatalogImage,
    CatalogImageTag,
    CatalogTag,
)
from yamm.apps.thumbnail_viewer.tagging import ensure_tags
from yamm.shared.database import affected_rows

if TYPE_CHECKING:
    import numpy as np

#: smallest cluster that is kept
MIN_SIZE = 3
#: clusters asked for (the default follows the number of images)
MIN_COUNT, MAX_COUNT = 2, 200
#: share of a cluster's images that must carry a tag for the name
NAME_SHARE = 0.3
#: tags named at most
NAME_TAGS = 2
#: parent of the tags proposed for topics
TAG_PARENT = "Thema"
#: overlap (shared images / bigger cluster) for a new cluster to keep a name given by hand
KEEP_OVERLAP = 0.5
_ITERATIONS = 30
_CHUNK = 4096


class TooFewImagesError(ValueError):
    """The images chosen are too few to find topics (the stored topics stay)."""


@dataclass(frozen=True, slots=True)
class Cluster:
    """A topic as stored."""

    id: int
    name: str
    size: int
    cover_id: int | None
    created_at: datetime
    #: the name was given by hand
    renamed: bool = False
    #: names proposed by the image model, best first
    suggestions: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Clustering:
    """The clusters found (indices into the clustered images)."""

    #: image index -> cluster number (``-1``: in no kept cluster)
    labels: list[int]
    #: kept clusters, biggest first: (image indices, index of the image nearest the centre)
    groups: list[tuple[list[int], int]]


def default_count(images: int) -> int:
    """Return how many clusters to look for in ``images`` (about √(n/2), 4 to 60)."""
    return max(4, min(60, round((images / 2) ** 0.5)))


def _assign(unit: np.ndarray, centres: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Return each vector's nearest centre and its cosine similarity (in chunks)."""
    import numpy as np

    labels = np.empty(len(unit), dtype=np.int64)
    best = np.empty(len(unit), dtype=np.float64)
    for start in range(0, len(unit), _CHUNK):
        similarity = unit[start : start + _CHUNK] @ centres.T
        labels[start : start + _CHUNK] = similarity.argmax(axis=1)
        best[start : start + _CHUNK] = similarity.max(axis=1)
    return labels, best


def kmeans(vectors: np.ndarray, count: int, seed: int = 0) -> Clustering:
    """Cluster ``vectors`` into at most ``count`` groups (spherical k-means++, see module)."""
    import numpy as np

    n = len(vectors)
    count = max(1, min(count, n))
    unit = vectors / np.maximum(np.linalg.norm(vectors, axis=1, keepdims=True), 1e-12)
    rng = np.random.default_rng(seed)
    # k-means++: the next centre is drawn far from the ones chosen so far
    chosen = [int(rng.integers(n))]
    closest = 1.0 - unit @ unit[chosen[0]]
    for _ in range(1, count):
        weights = np.maximum(closest, 0.0) ** 2
        total = float(weights.sum())
        pick = int(rng.choice(n, p=weights / total)) if total > 0 else int(rng.integers(n))
        chosen.append(pick)
        closest = np.minimum(closest, 1.0 - unit @ unit[pick])
    centres = unit[chosen].copy()
    labels = np.full(n, -1, dtype=np.int64)
    similarity = np.zeros(n)
    for _ in range(_ITERATIONS):
        new_labels, similarity = _assign(unit, centres)
        changed = int((new_labels != labels).sum())
        labels = new_labels
        for k in range(count):
            members = unit[labels == k]
            if len(members):
                centre = members.mean(axis=0)
                centres[k] = centre / max(float(np.linalg.norm(centre)), 1e-12)
            else:  # an empty cluster takes the image worst described by its centre
                worst = int(similarity.argmin())
                centres[k], labels[worst], similarity[worst] = unit[worst], k, 1.0
        if changed <= max(1, n // 1000):
            break
    groups: list[tuple[list[int], int]] = []
    for k in range(count):
        indices = np.flatnonzero(labels == k)
        if len(indices) >= MIN_SIZE:
            nearest = int(indices[int((unit[indices] @ centres[k]).argmax())])
            groups.append((indices.tolist(), nearest))
    groups.sort(key=lambda g: -len(g[0]))
    kept = {i: n for n, (members, _) in enumerate(groups) for i in members}
    return Clustering([kept.get(i, -1) for i in range(n)], groups)


async def _names(session: AsyncSession, members: dict[int, list[int]]) -> dict[int, str]:
    """Cluster id -> name from the user tags most of its images carry."""
    rows = await session.execute(
        select(ImageClusterMember.cluster_id, CatalogTag.name, func.count())
        .join(CatalogImageTag, CatalogImageTag.image_id == ImageClusterMember.image_id)
        .join(CatalogTag, CatalogTag.id == CatalogImageTag.tag_id)
        .where(~CatalogTag.path.startswith(INTERNAL_PREFIX), CatalogTag.path != "darktable")
        .group_by(ImageClusterMember.cluster_id, CatalogTag.name)
    )
    counts: dict[int, Counter[str]] = {}
    for cluster_id, name, count in rows:
        counts.setdefault(cluster_id, Counter())[name] += count
    names: dict[int, str] = {}
    for cluster_id, images in members.items():
        common = [
            tag
            for tag, count in sorted(
                counts.get(cluster_id, Counter()).items(), key=lambda t: (-t[1], t[0])
            )
            if count >= NAME_SHARE * len(images)
        ][:NAME_TAGS]
        names[cluster_id] = " · ".join(common)
    return names


async def rebuild_clusters(
    session: AsyncSession,
    model_name: str,
    count: int | None = None,
    scope: ImageFilter | None = None,
) -> list[Cluster]:
    """Cluster the analysed images and store the result.

    ``count``: clusters to look for (``None``: see :func:`default_count`). ``scope``: the
    images to group (default: all but rejected ones); missing files never take part and
    series are not stacked. Replaces the clusters stored before; the caller commits. Raises
    :class:`TooFewImagesError` (nothing is replaced) for fewer than :data:`MIN_SIZE` images.
    """
    wanted_ids = await image_id_query(session, replace(scope or ImageFilter(), stack_series=False))
    rows = (
        (
            await session.execute(
                select(CatalogImage.id, ImageClipEmbedding.embedding)
                .join(ImageClipEmbedding, ImageClipEmbedding.image_id == CatalogImage.id)
                .where(
                    ImageClipEmbedding.model_name == model_name,
                    CatalogImage.missing.is_(False),
                    CatalogImage.id.in_(wanted_ids),
                )
                .order_by(CatalogImage.id)
            )
        ).all()
        if wanted_ids is not None  # a tag of the filter is unknown: no image matches
        else []
    )
    if len(rows) < MIN_SIZE:
        raise TooFewImagesError(
            f"Zu wenige analysierte Bilder in dieser Auswahl ({len(rows)},"
            f" mindestens {MIN_SIZE}); die bisherigen Themen bleiben"
        )
    kept_names = await _renamed_members(session)
    await session.execute(delete(ImageCluster))
    ids = [r[0] for r in rows]

    def work() -> Clustering:
        import numpy as np

        vectors = np.asarray([list(r[1]) for r in rows], dtype=np.float32)
        wanted = max(MIN_COUNT, min(MAX_COUNT, count or default_count(len(ids))))
        # more clusters than MIN_SIZE images each could fill would mostly be dropped
        return kmeans(vectors, min(wanted, len(ids) // MIN_SIZE))

    found = await asyncio.to_thread(work)
    clusters = [
        ImageCluster(
            name="",
            size=len(members),
            cover_id=ids[cover],
            model_name=model_name,
        )
        for members, cover in found.groups
    ]
    session.add_all(clusters)
    await session.flush()
    session.add_all(
        ImageClusterMember(image_id=ids[i], cluster_id=cluster.id)
        for cluster, (members, _) in zip(clusters, found.groups, strict=True)
        for i in members
    )
    await session.flush()
    by_cluster = {
        c.id: [ids[i] for i in members]
        for c, (members, _) in zip(clusters, found.groups, strict=True)
    }
    names = await _names(session, by_cluster)
    handed_on = keep_names(kept_names, by_cluster)
    for number, cluster in enumerate(clusters, start=1):
        if cluster.id in handed_on:
            cluster.name, cluster.renamed = handed_on[cluster.id], True
        else:
            cluster.name = names[cluster.id] or f"Thema {number}"
    await session.flush()
    return await list_clusters(session)


async def _renamed_members(session: AsyncSession) -> list[tuple[str, set[int]]]:
    """Return the clusters named by hand: (name, image ids)."""
    rows = await session.execute(
        select(ImageCluster.id, ImageCluster.name, ImageClusterMember.image_id)
        .join(ImageClusterMember, ImageClusterMember.cluster_id == ImageCluster.id)
        .where(ImageCluster.renamed)
    )
    found: dict[int, tuple[str, set[int]]] = {}
    for cluster_id, name, image_id in rows:
        found.setdefault(cluster_id, (name, set()))[1].add(image_id)
    return list(found.values())


def keep_names(old: list[tuple[str, set[int]]], new: dict[int, list[int]]) -> dict[int, str]:
    """Map new cluster ids to the hand-given names of the old clusters they mostly continue.

    Pairs share at least :data:`KEEP_OVERLAP` of the bigger cluster's images; the best
    overlapping pairs are matched first, each old and new cluster once.
    """
    pairs: list[tuple[float, int, int]] = []
    for index, (_, images) in enumerate(old):
        for cluster_id, members in new.items():
            shared = len(images.intersection(members))
            overlap = shared / max(len(images), len(members), 1)
            if shared and overlap >= KEEP_OVERLAP:
                pairs.append((overlap, index, cluster_id))
    kept: dict[int, str] = {}
    used: set[int] = set()
    for _, index, cluster_id in sorted(pairs, key=lambda p: (-p[0], p[1], p[2])):
        if index not in used and cluster_id not in kept:
            used.add(index)
            kept[cluster_id] = old[index][0]
    return kept


async def rename_cluster(session: AsyncSession, cluster_id: int, name: str) -> Cluster | None:
    """Give a cluster ``name`` (blank: the name from its tags again); ``None``: unknown.

    The caller commits.
    """
    cluster = await session.get(ImageCluster, cluster_id)
    if cluster is None:
        return None
    name = " ".join(name.split())
    if name:
        cluster.name, cluster.renamed, cluster.suggestions = name, True, []
    else:
        members = await session.scalars(
            select(ImageClusterMember.image_id).where(ImageClusterMember.cluster_id == cluster_id)
        )
        tags = (await _names(session, {cluster_id: list(members)}))[cluster_id]
        if not tags:
            order = [c.id for c in await list_clusters(session)]
            tags = f"Thema {order.index(cluster_id) + 1}"
        cluster.name, cluster.renamed = tags, False
    await session.flush()
    return _cluster(cluster)


def _cluster(row: ImageCluster) -> Cluster:
    return Cluster(
        row.id,
        row.name,
        row.size,
        row.cover_id,
        row.created_at,
        row.renamed,
        tuple(row.suggestions),
    )


async def unnamed_clusters(session: AsyncSession) -> list[int]:
    """Return the ids of the topics called ``Thema N`` without suggested names, biggest first."""
    ids = await session.scalars(
        select(ImageCluster.id)
        .where(
            ImageCluster.renamed.is_(False),
            ImageCluster.name.regexp_match(r"^Thema \d+$"),
            func.cardinality(ImageCluster.suggestions) == 0,
        )
        .order_by(ImageCluster.size.desc(), ImageCluster.id)
    )
    return list(ids)


async def adopt_suggestions(session: AsyncSession) -> int:
    """Name every topic with suggestions after the best one, as if by hand; return how many.

    The caller commits.
    """
    rows = list(
        await session.scalars(
            select(ImageCluster).where(func.cardinality(ImageCluster.suggestions) > 0)
        )
    )
    for row in rows:
        row.name, row.renamed, row.suggestions = row.suggestions[0], True, []
    await session.flush()
    return len(rows)


async def drop_suggestions(session: AsyncSession, cluster_id: int) -> bool:
    """Discard the suggested names of a topic; ``False``: unknown topic. The caller commits."""
    cluster = await session.get(ImageCluster, cluster_id)
    if cluster is None:
        return False
    cluster.suggestions = []
    await session.flush()
    return True


async def list_clusters(session: AsyncSession) -> list[Cluster]:
    """Return the stored clusters, biggest first."""
    rows = await session.scalars(
        select(ImageCluster).order_by(ImageCluster.size.desc(), ImageCluster.id)
    )
    return [_cluster(c) for c in rows]


async def tag_cluster(session: AsyncSession, cluster_id: int, path: str) -> tuple[str, int] | None:
    """Give all images of a cluster the tag ``path`` (created if needed, a YAMM tag).

    Returns the tag's path and how many images got it newly; ``None``: unknown cluster.
    Raises :class:`~yamm.apps.thumbnail_viewer.tagging.TaggingError` for a bad path. The
    caller commits.
    """
    if await session.get(ImageCluster, cluster_id) is None:
        return None
    (tag,) = await ensure_tags(session, [path])
    result = await session.execute(
        insert(CatalogImageTag)
        .from_select(
            ["image_id", "tag_id", "source"],
            select(ImageClusterMember.image_id, literal(tag.id), literal(SOURCE_USER)).where(
                ImageClusterMember.cluster_id == cluster_id
            ),
        )
        .on_conflict_do_nothing()
    )
    return tag.path, affected_rows(result)
