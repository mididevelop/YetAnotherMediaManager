# The dependency aliases (``Annotated[..., Depends(arg)]``) are built from the host's
# arguments at runtime (``SearchDeps``), so they are no static type aliases.
# pyright: reportInvalidTypeForm=false
"""Topics: clusters of images with alike content (``/api/search/clusters``)."""

import asyncio
from collections.abc import Sequence

from fastapi import APIRouter, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.semantic_search.analysis import CLIP_MISSING, SemanticSearch
from yamm.apps.semantic_search.clusters import (
    Cluster,
    TooFewImagesError,
    adopt_suggestions,
    drop_suggestions,
    list_clusters,
    rebuild_clusters,
    rename_cluster,
    tag_cluster,
)
from yamm.apps.semantic_search.routes.deps import MODEL_NOT_OFFERED, SearchDeps
from yamm.apps.semantic_search.schemas import (
    ClusterOut,
    ClusterRenameRequest,
    ClusterRequest,
    ClustersOut,
    ClusterTagOut,
    ClusterTagRequest,
)
from yamm.apps.semantic_search.search import analysed_images
from yamm.apps.thumbnail_viewer.filters import to_filter
from yamm.apps.thumbnail_viewer.tagging import TaggingError


def add_topic_routes(router: APIRouter, deps: SearchDeps) -> None:
    """Add the routes listing, rebuilding, naming and tagging topics (one rebuild at a time)."""
    session_dep = deps.session
    search_dep = deps.search
    model_dep = deps.model

    def cluster_out(c: Cluster, model: bool = True) -> ClusterOut:
        return ClusterOut(
            id=c.id,
            name=c.name,
            size=c.size,
            cover_id=c.cover_id,
            created_at=c.created_at,
            renamed=c.renamed,
            suggestions=list(c.suggestions) if model else [],
        )

    async def clusters_out(
        session: AsyncSession, search: SemanticSearch, found: Sequence[Cluster], model: bool
    ) -> ClustersOut:
        return ClustersOut(
            clusters=[cluster_out(c, model) for c in found],
            analysed=await analysed_images(session, search.settings.model),
        )

    rebuilding = asyncio.Lock()

    @router.get("/clusters")
    async def clusters(session: session_dep, search: search_dep, model: model_dep) -> ClustersOut:
        """Return the topics (clusters of images with alike content), biggest first."""
        return await clusters_out(session, search, await list_clusters(session), model)

    @router.post("/clusters")
    async def rebuild(
        body: ClusterRequest, session: session_dep, search: search_dep, model: model_dep
    ) -> ClustersOut:
        """Cluster the analysed images (``filter``: which) again; replaces the topics before.

        Too few images: 422, the stored topics stay.

        Takes seconds to a minute for a big catalog; one rebuild runs at a time (409).
        """
        if not search.available:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, CLIP_MISSING)
        if rebuilding.locked():
            raise HTTPException(status.HTTP_409_CONFLICT, "topics are being calculated")
        async with rebuilding:
            scope = to_filter(body.filter) if body.filter else None
            try:
                found = await rebuild_clusters(session, search.settings.model, body.count, scope)
            except TooFewImagesError as exc:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
            return await clusters_out(session, search, found, model)

    @router.post("/clusters/adopt-suggestions")
    async def adopt(session: session_dep, search: search_dep, model: model_dep) -> ClustersOut:
        """Name every topic with suggested names after its best one."""
        if not model:
            raise HTTPException(status.HTTP_403_FORBIDDEN, MODEL_NOT_OFFERED)
        if rebuilding.locked():
            raise HTTPException(status.HTTP_409_CONFLICT, "topics are being calculated")
        await adopt_suggestions(session)
        return await clusters_out(session, search, await list_clusters(session), model)

    @router.delete("/clusters/{cluster_id}/suggestions", status_code=status.HTTP_204_NO_CONTENT)
    async def discard(cluster_id: int, session: session_dep) -> None:
        """Discard the suggested names of a topic."""
        if not await drop_suggestions(session, cluster_id):
            raise HTTPException(status.HTTP_404_NOT_FOUND, "no such topic")

    @router.patch("/clusters/{cluster_id}")
    async def rename(
        cluster_id: int, body: ClusterRenameRequest, session: session_dep
    ) -> ClusterOut:
        """Rename a topic (blank: named from its tags again); a rebuild keeps the name."""
        if rebuilding.locked():
            raise HTTPException(status.HTTP_409_CONFLICT, "topics are being calculated")
        renamed = await rename_cluster(session, cluster_id, body.name)
        if renamed is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "no such topic")
        return cluster_out(renamed)

    @router.post("/clusters/{cluster_id}/tag")
    async def tag(cluster_id: int, body: ClusterTagRequest, session: session_dep) -> ClusterTagOut:
        """Give all images of a topic a tag (created if needed); it outlasts a rebuild."""
        if rebuilding.locked():
            raise HTTPException(status.HTTP_409_CONFLICT, "topics are being calculated")
        try:
            tagged = await tag_cluster(session, cluster_id, body.path)
        except TaggingError as exc:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
        if tagged is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "no such topic")
        return ClusterTagOut(path=tagged[0], added=tagged[1])
