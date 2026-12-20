# The dependency aliases (``Annotated[..., Depends(arg)]``) are built from the host's
# arguments at runtime (``SearchDeps``), so they are no static type aliases.
# pyright: reportInvalidTypeForm=false
"""Judging images by their vectors: series outliers and the taste profile (read-only)."""

from fastapi import APIRouter, HTTPException, status

from yamm.apps.semantic_search.analysis import CLIP_MISSING
from yamm.apps.semantic_search.outliers import series_outliers
from yamm.apps.semantic_search.routes.deps import SearchDeps
from yamm.apps.semantic_search.schemas import (
    OutlierOut,
    SeriesOutliersOut,
    TasteImageOut,
    TasteOut,
)
from yamm.apps.semantic_search.taste import MIN_EXAMPLES, taste_report


def add_taste_routes(router: APIRouter, deps: SearchDeps) -> None:
    """Add the routes of series outliers and the taste profile (ratings and rejects)."""
    session_dep = deps.session
    search_dep = deps.search

    @router.get("/series/{series_id}/outliers")
    async def outliers(
        series_id: int, session: session_dep, search: search_dep
    ) -> SeriesOutliersOut:
        """Name the images of a series that look unlike the rest (analysed images only)."""
        if not search.available:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, CLIP_MISSING)
        found = await series_outliers(session, series_id, search.settings.model)
        return SeriesOutliersOut(
            analysed=found.analysed,
            images=found.images,
            outliers=[
                OutlierOut(id=o.image_id, path=o.path, distance=o.distance) for o in found.outliers
            ],
        )

    @router.get("/taste")
    async def taste(session: session_dep, search: search_dep) -> TasteOut:
        """Learn a taste profile from ratings and rejects; name probable rejects and favourites.

        Needs analysed images; nothing is changed. Without the ``clip`` extra (numpy): 503.
        """
        if not search.available:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, CLIP_MISSING)
        found = await taste_report(session, search.settings.model)
        return TasteOut(
            ready=found.ready,
            liked=found.liked,
            rejected=found.rejected,
            needed=MIN_EXAMPLES,
            unrated=found.unrated,
            accuracy=found.accuracy,
            auc=found.auc,
            rejects=[
                TasteImageOut(id=s.image_id, path=s.path, probability=s.probability)
                for s in found.rejects or []
            ],
            favorites=[
                TasteImageOut(id=s.image_id, path=s.path, probability=s.probability)
                for s in found.favorites or []
            ],
            rejects_total=found.rejects_total,
            favorites_total=found.favorites_total,
        )
