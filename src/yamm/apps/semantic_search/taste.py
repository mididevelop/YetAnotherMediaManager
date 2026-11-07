"""A taste profile learnt from your own ratings and rejects, on the SigLIP vectors.

Positive examples are images rated :data:`LIKE_RATING` stars or more, negative ones are
rejected images. A logistic regression (numpy, L2-regularised, balanced classes) learns
which directions of the image vectors you like; unrated images are then scored by the
probability that you would like them. Nothing is written: the report names images that
are very probably rejects or favourites, to look at and decide.

The quality is measured on every fifth example held out of the training (accuracy and
AUC); with fewer than :data:`MIN_EXAMPLES` examples of a kind no profile is made.
numpy is imported when a profile is made (it comes with the ``clip`` extra).
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.semantic_search.models import ImageClipEmbedding
from yamm.apps.thumbnail_viewer.models import CatalogImage

if TYPE_CHECKING:
    import numpy as np

#: stars from which an image counts as liked
LIKE_RATING = 4
#: examples of each kind needed for a profile
MIN_EXAMPLES = 30
#: probability of liking from which an unrated image is a probable favourite ...
FAVORITE_FROM = 0.8
#: ... and up to which it is a probable reject
REJECT_UP_TO = 0.2
#: images named per list at most (the most certain ones)
MAX_LISTED = 1000
#: every n-th example is held out to measure the quality
HOLDOUT_EVERY = 5
#: Newton steps at most, and the L2 weight (strong: few examples, many dimensions)
_STEPS = 25
_L2 = 10.0


@dataclass(frozen=True, slots=True)
class Scored:
    """An unrated image and the probability that you like it (0..1)."""

    image_id: int
    path: str
    probability: float


@dataclass(frozen=True, slots=True)
class TasteReport:
    """What the profile knows and finds (``ready`` False: too few examples)."""

    liked: int
    rejected: int
    #: unrated images with a vector (the ones scored)
    unrated: int
    ready: bool
    #: share of held-out examples classified correctly, and the area under the ROC curve
    accuracy: float | None = None
    auc: float | None = None
    #: most certain first
    rejects: list[Scored] | None = None
    favorites: list[Scored] | None = None
    #: number of unrated images beyond what is listed
    rejects_total: int = 0
    favorites_total: int = 0


def _sigmoid(z: np.ndarray) -> np.ndarray:
    import numpy as np

    return 1.0 / (1.0 + np.exp(-np.clip(z, -30.0, 30.0)))


def fit(x: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, float]:
    """Return weights and bias of a logistic regression of ``y`` (0/1) on ``x``.

    Balanced classes and L2 regularisation (not on the bias), solved by iteratively
    reweighted least squares; ``x`` is expected to be standardised (see :func:`standardise`).
    """
    import numpy as np

    n = len(y)
    a = np.hstack([x, np.ones((n, 1))])
    positives = max(float(y.sum()), 1.0)
    negatives = max(float(n - y.sum()), 1.0)
    sample = np.where(y == 1, 0.5 * n / positives, 0.5 * n / negatives)
    ridge = np.full(a.shape[1], _L2)
    ridge[-1] = 1e-6
    beta = np.zeros(a.shape[1])
    for _ in range(_STEPS):
        p = _sigmoid(a @ beta)
        gradient = a.T @ (sample * (p - y)) + ridge * beta
        hessian = (a * (sample * p * (1.0 - p) + 1e-9)[:, None]).T @ a + np.diag(ridge)
        step = np.linalg.solve(hessian, gradient)
        beta -= step
        if float(np.abs(step).max()) < 1e-6:
            break
    return beta[:-1], float(beta[-1])


def standardise(x: np.ndarray, mean: np.ndarray, spread: np.ndarray) -> np.ndarray:
    """Return ``x`` centred on ``mean`` and divided by ``spread``."""
    return (x - mean) / spread


def auc_score(scores: np.ndarray, y: np.ndarray) -> float:
    """Return the probability that a positive scores above a negative (ties count half)."""
    positives, negatives = scores[y == 1], scores[y == 0]
    if not len(positives) or not len(negatives):
        return float("nan")
    wins = (positives[:, None] > negatives[None, :]).sum()
    ties = (positives[:, None] == negatives[None, :]).sum()
    return float((wins + 0.5 * ties) / (len(positives) * len(negatives)))


def build_profile(
    x: np.ndarray, y: np.ndarray
) -> tuple[np.ndarray, np.ndarray, np.ndarray, float, float, float]:
    """Fit on all examples; return mean, spread, weights, bias, accuracy and AUC.

    The last two come from a model fitted without every :data:`HOLDOUT_EVERY`-th example
    and tested on those.
    """
    import numpy as np

    mean = x.mean(axis=0)
    spread = x.std(axis=0) + 1e-6
    z = standardise(x, mean, spread)
    held = np.arange(len(y)) % HOLDOUT_EVERY == 0
    weights, bias = fit(z[~held], y[~held])
    probabilities = _sigmoid(z[held] @ weights + bias)
    accuracy = float(((probabilities >= 0.5) == (y[held] == 1)).mean())
    auc = auc_score(probabilities, y[held])
    weights, bias = fit(z, y)
    return mean, spread, weights, bias, accuracy, auc


async def _examples(
    session: AsyncSession, model_name: str
) -> tuple[list[int], list[list[float]], list[int]]:
    """Image ids, vectors and labels (1 liked, 0 rejected) of the rated images."""
    rows = await session.execute(
        select(
            CatalogImage.id,
            ImageClipEmbedding.embedding,
            CatalogImage.rejected,
            CatalogImage.rating,
        )
        .join(ImageClipEmbedding, ImageClipEmbedding.image_id == CatalogImage.id)
        .where(
            ImageClipEmbedding.model_name == model_name,
            CatalogImage.missing.is_(False),
            CatalogImage.rejected | (CatalogImage.rating >= LIKE_RATING),
        )
        .order_by(CatalogImage.id)
    )
    ids, vectors, labels = [], [], []
    for image_id, vector, rejected, _rating in rows:
        ids.append(image_id)
        vectors.append(list(vector))
        labels.append(0 if rejected else 1)
    return ids, vectors, labels


async def _count_examples(session: AsyncSession, model_name: str) -> tuple[int, int]:
    """Return (liked, rejected) images with a vector."""
    from sqlalchemy import func

    rows = await session.execute(
        select(CatalogImage.rejected, func.count())
        .join(ImageClipEmbedding, ImageClipEmbedding.image_id == CatalogImage.id)
        .where(
            ImageClipEmbedding.model_name == model_name,
            CatalogImage.missing.is_(False),
            CatalogImage.rejected | (CatalogImage.rating >= LIKE_RATING),
        )
        .group_by(CatalogImage.rejected)
    )
    counts = {rejected: count for rejected, count in rows}
    return counts.get(False, 0), counts.get(True, 0)


async def _unrated(
    session: AsyncSession, model_name: str
) -> tuple[list[Scored], list[list[float]]]:
    rows = await session.execute(
        select(CatalogImage.id, CatalogImage.path, ImageClipEmbedding.embedding)
        .join(ImageClipEmbedding, ImageClipEmbedding.image_id == CatalogImage.id)
        .where(
            ImageClipEmbedding.model_name == model_name,
            CatalogImage.missing.is_(False),
            CatalogImage.rejected.is_(False),
            CatalogImage.rating == 0,
        )
        .order_by(CatalogImage.id)
    )
    images, vectors = [], []
    for image_id, path, vector in rows:
        images.append(Scored(image_id, path, 0.0))
        vectors.append(list(vector))
    return images, vectors


def score_unrated(
    images: list[Scored],
    vectors: list[list[float]],
    mean: np.ndarray,
    spread: np.ndarray,
    weights: np.ndarray,
    bias: float,
) -> list[Scored]:
    """Return ``images`` with the probability that you like them."""
    import numpy as np

    if not images:
        return []
    z = standardise(np.asarray(vectors, dtype=np.float64), mean, spread)
    probabilities = _sigmoid(z @ weights + bias)
    return [
        Scored(i.image_id, i.path, float(p)) for i, p in zip(images, probabilities, strict=True)
    ]


def report_from(
    liked: int, rejected: int, scored: list[Scored], accuracy: float, auc: float
) -> TasteReport:
    """Make the report: the most certain probable rejects and favourites of ``scored``."""
    rejects = sorted(
        (s for s in scored if s.probability <= REJECT_UP_TO), key=lambda s: s.probability
    )
    favorites = sorted(
        (s for s in scored if s.probability >= FAVORITE_FROM), key=lambda s: -s.probability
    )
    return TasteReport(
        liked=liked,
        rejected=rejected,
        unrated=len(scored),
        ready=True,
        accuracy=accuracy,
        auc=auc,
        rejects=rejects[:MAX_LISTED],
        favorites=favorites[:MAX_LISTED],
        rejects_total=len(rejects),
        favorites_total=len(favorites),
    )


async def taste_report(session: AsyncSession, model_name: str) -> TasteReport:
    """Learn the profile from the rated images and score the unrated ones (blocking CPU part).

    Without :data:`MIN_EXAMPLES` liked and rejected images the report is not ``ready``.
    """
    import asyncio

    import numpy as np

    liked, rejected = await _count_examples(session, model_name)
    if liked < MIN_EXAMPLES or rejected < MIN_EXAMPLES:
        return TasteReport(liked, rejected, 0, ready=False)
    _, vectors, labels = await _examples(session, model_name)
    images, unrated_vectors = await _unrated(session, model_name)

    def work() -> TasteReport:
        x = np.asarray(vectors, dtype=np.float64)
        y = np.asarray(labels, dtype=np.float64)
        mean, spread, weights, bias, accuracy, auc = build_profile(x, y)
        scored = score_unrated(images, unrated_vectors, mean, spread, weights, bias)
        return report_from(liked, rejected, scored, accuracy, auc)

    return await asyncio.to_thread(work)
