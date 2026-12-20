# The dependency aliases (``Annotated[..., Depends(arg)]``) are built from the host's
# arguments at runtime (``SearchDeps``), so they are no static type aliases.
# pyright: reportInvalidTypeForm=false
"""How images fit their prompts: fit, coverage of phrases, variants (read-only)."""

from fastapi import APIRouter, HTTPException, status

from yamm.apps.semantic_search.analysis import CLIP_MISSING
from yamm.apps.semantic_search.coverage import prompt_coverage, prompt_variants
from yamm.apps.semantic_search.coverage_report import (
    MIN_TEXTS,
    NO_EFFECT,
    PhraseEffect,
    coverage_report,
)
from yamm.apps.semantic_search.prompt_fit import prompt_fit
from yamm.apps.semantic_search.routes.deps import SearchDeps
from yamm.apps.semantic_search.schemas import (
    AlternativeOut,
    CoveragePieceOut,
    CoverageReportOut,
    PhraseEffectOut,
    PoorFitOut,
    PromptCoverageOut,
    PromptFitOut,
    PromptVariantsOut,
    VariantImageOut,
)
from yamm.apps.semantic_search.variant_fit import variant_fits


def add_prompt_routes(router: APIRouter, deps: SearchDeps) -> None:
    """Add the routes of prompt fit, prompt coverage (catalog, one image) and variants."""
    session_dep = deps.session
    search_dep = deps.search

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
