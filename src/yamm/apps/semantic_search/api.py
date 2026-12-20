# pyright: reportInvalidTypeForm=false
"""Router of the semantic search (``/api/search``), hosted by the thumbnail viewer.

Statistics, the analysis job (started by hand; it also runs after each import) and tag
suggestions for selected images (together, or each image on its own). The search itself
is part of the catalog search (``/api/catalog/images/semantic``), where the catalog
filters apply.
"""

from collections.abc import Callable

from fastapi import APIRouter, HTTPException, status

from yamm.apps.duplicate_finder.api import job_out
from yamm.apps.duplicate_finder.schemas import JobOut
from yamm.apps.semantic_search.analysis import CLIP_ANALYSIS, CLIP_MISSING, SemanticSearch
from yamm.apps.semantic_search.routes.deps import SearchDeps, SessionGetter
from yamm.apps.semantic_search.routes.prompts import add_prompt_routes
from yamm.apps.semantic_search.routes.tags import add_tag_routes
from yamm.apps.semantic_search.routes.taste import add_taste_routes
from yamm.apps.semantic_search.routes.topics import add_topic_routes
from yamm.apps.semantic_search.schemas import SearchStatsOut
from yamm.apps.semantic_search.search import analysed_images, unanalysed_images
from yamm.shared.jobs import Job


def _always() -> bool:
    return True


def _never() -> bool:
    return False


def create_router(
    get_session: SessionGetter,
    get_search: Callable[..., SemanticSearch],
    model_offered: Callable[..., bool] = _always,
    names_offered: Callable[..., bool] = _never,
) -> APIRouter:
    """Build the ``/api/search`` router on the host app's dependencies.

    ``model_offered`` tells whether the catalog in use offers the vision-language model:
    without it neither its tag proposals nor its topic names are shown. ``names_offered``
    tells whether its file names hold names: then tags are suggested from them too.
    """
    router = APIRouter(prefix="/api/search", tags=["search"])
    deps = SearchDeps.of(get_session, get_search, model_offered, names_offered)
    session_dep, search_dep = deps.session, deps.search

    def analysis(search: SemanticSearch, job_id: str) -> Job:
        """Return an analysis job of the semantic search or raise 404."""
        job = search.jobs.get(job_id)
        if job is None or job.kind != CLIP_ANALYSIS:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown job")
        return job

    @router.get("/stats")
    async def stats(session: session_dep, search: search_dep) -> SearchStatsOut:
        """Return the number of analysed catalog images and of those still to analyse."""
        model = search.settings.model
        return SearchStatsOut(
            analysed=await analysed_images(session, model),
            unanalysed=await unanalysed_images(session, model),
            available=search.available,
            model=model,
        )

    @router.post("/analyse", status_code=status.HTTP_202_ACCEPTED)
    async def start_analysis(search: search_dep) -> JobOut:
        """Analyse the catalog images without a current vector in the background."""
        if not search.available:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, CLIP_MISSING)
        return job_out(search.submit_analysis())

    @router.get("/jobs")
    async def list_jobs(search: search_dep) -> list[JobOut]:
        """Return the analyses of the semantic search, newest first."""
        return [job_out(j) for j in search.jobs.list() if j.kind == CLIP_ANALYSIS]

    @router.get("/jobs/{job_id}")
    async def get_job(job_id: str, search: search_dep) -> JobOut:
        """Return one analysis with its progress or result."""
        return job_out(analysis(search, job_id))

    @router.post("/jobs/{job_id}/cancel")
    async def cancel_job(job_id: str, search: search_dep) -> JobOut:
        """Stop a queued or running analysis; vectors computed so far stay stored."""
        job = analysis(search, job_id)
        if not search.jobs.cancel(job_id):
            raise HTTPException(status.HTTP_409_CONFLICT, f"job is {job.status.value}")
        return job_out(job)

    add_topic_routes(router, deps)
    add_taste_routes(router, deps)
    add_prompt_routes(router, deps)
    add_tag_routes(router, deps)
    return router
