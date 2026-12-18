# The router factory's dependency aliases (``Annotated[..., Depends(arg)]``) use its own
# arguments, so they cannot be module-level type aliases; FastAPI resolves them at runtime.
# pyright: reportInvalidTypeForm=false
"""Router of the semantic search (``/api/search``), hosted by the thumbnail viewer.

Statistics, the analysis job (started by hand; it also runs after each import) and tag
suggestions for selected images (together, or each image on its own). The search itself
is part of the catalog search (``/api/catalog/images/semantic``), where the catalog
filters apply.
"""

import asyncio
from collections.abc import AsyncIterator, Callable, Sequence
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.duplicate_finder.api import job_out
from yamm.apps.duplicate_finder.schemas import JobOut
from yamm.apps.semantic_search.analysis import CLIP_ANALYSIS, CLIP_MISSING, SemanticSearch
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
from yamm.apps.semantic_search.coverage import prompt_coverage, prompt_variants
from yamm.apps.semantic_search.coverage_report import (
    MIN_TEXTS,
    NO_EFFECT,
    PhraseEffect,
    coverage_report,
)
from yamm.apps.semantic_search.outliers import series_outliers
from yamm.apps.semantic_search.prompt_fit import prompt_fit
from yamm.apps.semantic_search.schemas import (
    AlternativeOut,
    ClusterOut,
    ClusterRenameRequest,
    ClusterRequest,
    ClustersOut,
    ClusterTagOut,
    ClusterTagRequest,
    CoveragePieceOut,
    CoverageReportOut,
    ImageTagSuggestionsIn,
    ImageTagSuggestionsOut,
    OutlierOut,
    PhraseEffectOut,
    PoorFitOut,
    PromptCoverageOut,
    PromptFitOut,
    PromptVariantsOut,
    SearchStatsOut,
    SeriesOutliersOut,
    TagSuggestionOut,
    TagSuggestionsIn,
    TagSuggestionsOut,
    TasteImageOut,
    TasteOut,
    VariantImageOut,
)
from yamm.apps.semantic_search.search import analysed_images, unanalysed_images
from yamm.apps.semantic_search.tag_suggestions import (
    TagSuggestion,
    TextEncoder,
    suggest_tags,
    suggest_tags_per_image,
)
from yamm.apps.semantic_search.taste import MIN_EXAMPLES, taste_report
from yamm.apps.semantic_search.variant_fit import variant_fits
from yamm.apps.thumbnail_viewer.filters import to_filter
from yamm.apps.thumbnail_viewer.tagging import TaggingError
from yamm.shared.jobs import Job
from yamm.shared.logging import get_logger

log = get_logger(__name__)

#: refusal of the vision-language model's results in a catalog type without it
MODEL_NOT_OFFERED = "the catalog does not offer the vision-language model (catalog type)"

type SessionGetter = Callable[..., AsyncIterator[AsyncSession]]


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
    session_dep = Annotated[AsyncSession, Depends(get_session, scope="function")]
    search_dep = Annotated[SemanticSearch, Depends(get_search)]
    model_dep = Annotated[bool, Depends(model_offered)]
    names_dep = Annotated[bool, Depends(names_offered)]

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

    @router.get("/prompt-fit")
    async def fit(session: session_dep, search: search_dep) -> PromptFitOut:
        """Name the images that fit their prompt clearly worse than usual (nothing changed).

        Needs the analysis (images and prompt texts); without the ``clip`` extra: 503.
        """
        if not search.available:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, CLIP_MISSING)
        model = search.settings.model
        found = await prompt_fit(session, model, await variant_fits(session, model))
        return PromptFitOut(
            images=found.images,
            missing=found.missing,
            poor=[
                PoorFitOut(id=p.image_id, path=p.path, fit=p.fit, z=p.z, group=p.group)
                for p in found.poor
            ],
            poor_total=found.poor_total,
        )

    @router.get("/prompt-coverage")
    async def catalog_coverage(session: session_dep, search: search_dep) -> CoverageReportOut:
        """Tell which phrases make a visible difference and how variants fare (read-only).

        Needs the analysis (images and prompt phrases); without the ``clip`` extra: 503.
        """
        if not search.available:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, CLIP_MISSING)
        found = await coverage_report(session, search.settings.model)

        def effect(e: PhraseEffect) -> PhraseEffectOut:
            return PhraseEffectOut(phrase=e.phrase, effect=e.effect, images=e.images, texts=e.texts)

        return CoverageReportOut(
            images=found.images,
            missing_images=found.missing_images,
            missing_phrases=found.missing_phrases,
            judged=found.judged,
            min_texts=MIN_TEXTS,
            no_effect=NO_EFFECT,
            weakest=[effect(e) for e in found.weakest],
            strongest=[effect(e) for e in found.strongest],
            alternatives=[
                AlternativeOut(
                    phrase=a.phrase,
                    images=a.images,
                    rated=a.rated,
                    mean_rating=a.mean_rating,
                    good=a.good,
                    rejected=a.rejected,
                    paths=a.paths,
                )
                for a in found.alternatives
            ],
            unclear=found.unclear,
        )

    @router.get("/prompt-coverage/{image_id}")
    async def coverage(
        image_id: int, session: session_dep, search: search_dep
    ) -> PromptCoverageOut:
        """Tell which parts of its prompt an image shows (nothing changed).

        Needs the analysis (image and prompt phrases); without the ``clip`` extra: 503,
        an image without a prompt: 404.
        """
        if not search.available:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, CLIP_MISSING)
        found = await prompt_coverage(session, image_id, search.settings.model)
        if found is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "image has no prompt")
        return PromptCoverageOut(
            image_id=image_id,
            text=found.text,
            analysed=found.analysed,
            group=found.group,
            pieces=[
                CoveragePieceOut(
                    start=s.piece.start,
                    end=s.piece.end,
                    phrase=s.piece.phrase,
                    kind=s.piece.kind,
                    group=s.piece.group,
                    verdict=s.verdict,
                    z=s.z,
                    peer_z=s.peer_z,
                )
                for s in found.pieces
            ],
        )

    @router.get("/prompt-variants")
    async def variants(hash: str, session: session_dep, search: search_dep) -> PromptVariantsOut:
        """Tell which alternative of each ``{a|b}`` group the images of a prompt text show.

        ``hash``: the prompt's ``effective_hash``. Nothing is changed; without the ``clip``
        extra: 503, an unknown prompt text: 404.
        """
        if not search.available:
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, CLIP_MISSING)
        found = await prompt_variants(session, hash, search.settings.model)
        if found is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown prompt")
        return PromptVariantsOut(
            groups=[g.alternatives for g in found.groups],
            analysed=found.analysed,
            images=[
                VariantImageOut(
                    id=i.image_id,
                    path=i.path,
                    rating=i.rating,
                    rejected=i.rejected,
                    chosen=i.chosen,
                )
                for i in found.images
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

    @router.post("/tag-suggestions")
    async def tag_suggestions(
        body: TagSuggestionsIn,
        session: session_dep,
        search: search_dep,
        model: model_dep,
        names: names_dep,
    ) -> TagSuggestionsOut:
        """Suggest tags for catalog images: from similar tagged images and the content.

        Without the model (no ``clip`` extra, not loadable) only similar images count.
        """
        found = await suggest_tags(
            session,
            body.image_ids,
            search.settings.model,
            _tag_encoder(search),
            proposals=model,
            file_names=names,
        )
        return TagSuggestionsOut(
            suggestions=[_suggestion_out(t) for t in found.tags],
            images=found.images,
            analysed=found.analysed,
            content=found.content,
        )

    @router.post("/tag-suggestions/per-image")
    async def tag_suggestions_per_image(
        body: ImageTagSuggestionsIn,
        session: session_dep,
        search: search_dep,
        model: model_dep,
        names: names_dep,
    ) -> ImageTagSuggestionsOut:
        """Suggest tags for each image on its own (tagging many images at once).

        Images not analysed for the search by content are left out of the answer.
        """
        found = await suggest_tags_per_image(
            session,
            body.image_ids,
            search.settings.model,
            _tag_encoder(search),
            proposals=model,
            file_names=names,
        )
        return ImageTagSuggestionsOut(
            images={i: [_suggestion_out(t) for t in tags] for i, tags in found.images.items()},
            content=found.content,
        )

    return router


def _suggestion_out(suggestion: TagSuggestion) -> TagSuggestionOut:
    return TagSuggestionOut(
        id=suggestion.id,
        path=suggestion.path,
        similar=suggestion.similar,
        content=suggestion.content,
        vlm=suggestion.vlm,
        prompt=suggestion.prompt,
        file=suggestion.file,
    )


def _tag_encoder(search: SemanticSearch) -> TextEncoder | None:
    """Encode tag names with the search's model; ``None`` without it, on errors."""
    if not search.available:
        return None

    async def encode(texts: Sequence[str]) -> list[list[float]] | None:
        try:
            return await search.encode_texts(texts)
        except Exception:  # download or load error of the model
            log.exception("tag suggestions: cannot load %s", search.settings.model)
            return None

    return encode
