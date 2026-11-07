"""Topics: clusters of catalog images with alike content, from their SigLIP vectors.

Spherical k-means (numpy) on the unit vectors groups the analysed images; clusters of
fewer than :data:`MIN_SIZE` images are dropped. A cluster is named after the tags most of
its images share (``Thema N`` if there are none) and shown with the image nearest to its
centre. Rebuilding replaces all clusters; nothing else is changed. New images join only
the next rebuild.
"""

import asyncio
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.darktable_manager.tags import INTERNAL_PREFIX
from yamm.apps.semantic_search.models import ImageClipEmbedding, ImageCluster, ImageClusterMember
from yamm.apps.thumbnail_viewer.models import CatalogImage, CatalogImageTag, CatalogTag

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
_ITERATIONS = 30
_CHUNK = 4096


@dataclass(frozen=True, slots=True)
class Cluster:
    """A topic as stored."""

    id: int
    name: str
    size: int
    cover_id: int | None
    created_at: datetime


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
    session: AsyncSession, model_name: str, count: int | None = None
) -> list[Cluster]:
    """Cluster the analysed images (present files only) and store the result.

    ``count``: clusters to look for (``None``: see :func:`default_count`). Replaces the
    clusters stored before; the caller commits.
    """
    rows = (
        await session.execute(
            select(CatalogImage.id, ImageClipEmbedding.embedding)
            .join(ImageClipEmbedding, ImageClipEmbedding.image_id == CatalogImage.id)
            .where(ImageClipEmbedding.model_name == model_name, CatalogImage.missing.is_(False))
            .order_by(CatalogImage.id)
        )
    ).all()
    await session.execute(delete(ImageCluster))
    if len(rows) < MIN_SIZE:
        return []
    ids = [r[0] for r in rows]

    def work() -> Clustering:
        import numpy as np

        vectors = np.asarray([list(r[1]) for r in rows], dtype=np.float32)
        wanted = max(MIN_COUNT, min(MAX_COUNT, count or default_count(len(ids))))
        return kmeans(vectors, wanted)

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
    for number, cluster in enumerate(clusters, start=1):
        cluster.name = names[cluster.id] or f"Thema {number}"
    await session.flush()
    return await list_clusters(session)


async def list_clusters(session: AsyncSession) -> Sequence[Cluster]:
    """Return the stored clusters, biggest first."""
    rows = await session.scalars(
        select(ImageCluster).order_by(ImageCluster.size.desc(), ImageCluster.id)
    )
    return [Cluster(c.id, c.name, c.size, c.cover_id, c.created_at) for c in rows]
