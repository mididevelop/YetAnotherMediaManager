# The router factory's dependency aliases (``Annotated[..., Depends(arg)]``) use its own
# arguments, so they cannot be module-level type aliases; FastAPI resolves them at runtime.
# pyright: reportInvalidTypeForm=false
"""Prompt endpoints (``/api/prompts``), mounted by the app that owns the database session.

Importing sidecars is long-running and therefore a job of the hosting app; this router
reads prompts, marks favorites and moves sidecars without image into the trash folder
the app provides.
"""

import asyncio
from collections.abc import AsyncIterator, Callable
from datetime import datetime
from pathlib import Path
from typing import Annotated, TypedDict

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.prompt_manager.cleanup import trash_orphans
from yamm.apps.prompt_manager.family_queries import prompt_families, prompt_files
from yamm.apps.prompt_manager.importer import explain_unlinked
from yamm.apps.prompt_manager.insights import MIN_SIDE, Dimension, generator_stats, phrase_stats
from yamm.apps.prompt_manager.models import Prompt, PromptSuggestion
from yamm.apps.prompt_manager.queries import (
    PromptGroup,
    PromptOrder,
    prompt_detail,
    prompt_stats,
    search_prompts,
    set_favorite,
    unlinked_prompts,
)
from yamm.apps.prompt_manager.schemas import (
    ChangeOut,
    FamilyMemberOut,
    FamilyOut,
    FamilyPageOut,
    FavoriteOut,
    GeneratorStatsOut,
    OrphanTrashIn,
    OrphanTrashOut,
    PhraseOut,
    PhrasesOut,
    PromptFilesIn,
    PromptFilesOut,
    PromptGroupOut,
    PromptOut,
    PromptPageOut,
    PromptStatsOut,
    SettingStatsOut,
    SuggestionOut,
    UnlinkedPageOut,
    UnlinkedPromptOut,
)

#: a FastAPI dependency yielding the request's session (it may take dependencies itself)
SessionFactory = Callable[..., AsyncIterator[AsyncSession]]


class _Params(TypedDict):
    """The generation parameters of ``PromptParams``, read from a ``Prompt``."""

    model: str | None
    sampler: str | None
    seed: int | None
    steps: int | None
    cfg_scale: float | None
    width: int | None
    height: int | None
    generated_at: datetime | None


def _params(prompt: Prompt) -> _Params:
    return {
        "model": prompt.model,
        "sampler": prompt.sampler,
        "seed": prompt.seed,
        "steps": prompt.steps,
        "cfg_scale": prompt.cfg_scale,
        "width": prompt.width,
        "height": prompt.height,
        "generated_at": prompt.generated_at,
    }


def group_out(group: PromptGroup) -> PromptGroupOut:
    """Return the list entry of a prompt group."""
    p = group.prompt
    return PromptGroupOut(
        id=p.id,
        effective_hash=p.effective_hash,
        effective=p.effective,
        negative=p.negative,
        files=group.files,
        images=group.images,
        favorite=group.favorite,
        sample_image_ids=group.sample_image_ids,
        **_params(p),
    )


def create_router(
    get_session: SessionFactory,
    get_trash_dir: Callable[..., Path] | None = None,
    require_prompts: Callable[..., None] | None = None,
) -> APIRouter:
    """Return the prompt router using the app's ``get_session`` dependency.

    ``get_trash_dir`` is a dependency returning the trash folder (raising if files must
    not be moved); without it sidecars cannot be deleted. ``require_prompts`` raises if
    the catalog in use offers no prompts: it guards what changes data or moves files
    (marking favorites, trashing sidecars); reading and discarding stay allowed.
    """
    router = APIRouter(prefix="/api/prompts", tags=["prompts"])
    guarded = [Depends(require_prompts)] if require_prompts is not None else []
    # commit before the response is sent (see the thumbnail viewer's ``SessionDep``)
    session_dep = Annotated[AsyncSession, Depends(get_session, scope="function")]

    @router.get("")
    async def list_prompts(
        session: session_dep,
        q: str | None = None,
        favorites: bool = False,
        linked: bool | None = None,
        order: PromptOrder = PromptOrder.NEWEST,
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> PromptPageOut:
        """Search prompts (full text over the effective prompt), grouped by text."""
        page = await search_prompts(
            session,
            q,
            favorites=favorites,
            linked=linked,
            order=order,
            limit=limit,
            offset=offset,
        )
        return PromptPageOut(
            total=page.total, offset=offset, items=[group_out(g) for g in page.groups]
        )

    @router.get("/stats")
    async def stats(session: session_dep) -> PromptStatsOut:
        """Return the number of sidecars, distinct texts and images with a prompt."""
        files, texts, images, unlinked = await prompt_stats(session)
        return PromptStatsOut(files=files, texts=texts, images=images, unlinked=unlinked)

    @router.get("/generators")
    async def generators(session: session_dep) -> GeneratorStatsOut:
        """Per model, sampler, steps and CFG scale: images, ratings and rejects."""
        found = await generator_stats(session)

        def out(dimension: Dimension) -> list[SettingStatsOut]:
            return [
                SettingStatsOut.model_validate(s, from_attributes=True)
                for s in found.settings[dimension]
            ]

        return GeneratorStatsOut(
            images=found.images,
            model=out(Dimension.MODEL),
            sampler=out(Dimension.SAMPLER),
            steps=out(Dimension.STEPS),
            cfg=out(Dimension.CFG),
        )

    @router.get("/families")
    async def families(
        session: session_dep,
        limit: Annotated[int, Query(ge=1, le=100)] = 20,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> FamilyPageOut:
        """Prompt texts differing in a few places, grouped; the most images first."""
        page = await prompt_families(session, offset, limit)
        return FamilyPageOut(
            total=page.total,
            texts=page.texts,
            offset=offset,
            families=[
                FamilyOut(
                    images=f.images,
                    members=[
                        FamilyMemberOut(
                            effective_hash=m.effective_hash,
                            text=m.text,
                            images=m.images,
                            rated=m.rated,
                            mean_rating=m.mean_rating,
                            rejected=m.rejected,
                            changes=[ChangeOut(before=c.before, after=c.after) for c in m.changes],
                            sample_image_ids=m.sample_image_ids,
                        )
                        for m in f.members
                    ],
                )
                for f in page.families
            ],
        )

    @router.post("/files")
    async def files(body: PromptFilesIn, session: session_dep) -> PromptFilesOut:
        """Return the files of the present images of these prompt texts (at most 5000)."""
        return PromptFilesOut(paths=await prompt_files(session, body.hashes))

    @router.get("/phrases")
    async def phrases(session: session_dep) -> PhrasesOut:
        """Prompt phrases occurring clearly more often with good or with rejected images."""
        found = await phrase_stats(session)
        return PhrasesOut(
            good=found.good,
            rejected=found.rejected,
            ready=found.ready,
            needed=MIN_SIDE,
            favoured=[PhraseOut.model_validate(p, from_attributes=True) for p in found.favoured],
            avoided=[PhraseOut.model_validate(p, from_attributes=True) for p in found.avoided],
        )

    @router.get("/unlinked")
    async def unlinked(
        session: session_dep,
        limit: Annotated[int, Query(ge=1, le=500)] = 100,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> UnlinkedPageOut:
        """List the sidecars without catalog image and why (image missing or not imported)."""
        total, prompts = await unlinked_prompts(session, limit=limit, offset=offset)
        reasons = await asyncio.to_thread(explain_unlinked, prompts)
        return UnlinkedPageOut(
            total=total,
            offset=offset,
            items=[
                UnlinkedPromptOut(
                    id=p.id, source_path=p.source_path, key=p.key, reason=reason, image=image
                )
                for p, (reason, image) in zip(prompts, reasons, strict=True)
            ],
        )

    if get_trash_dir is not None:
        trash_dep = Annotated[Path, Depends(get_trash_dir)]

        @router.post("/unlinked/trash", dependencies=guarded)
        async def trash_unlinked(
            body: OrphanTrashIn, session: session_dep, trash_dir: trash_dep
        ) -> OrphanTrashOut:
            """Move the sidecars without any image of their name into the trash folder."""
            report = await trash_orphans(session, trash_dir, ids=body.ids, dry_run=body.dry_run)
            return OrphanTrashOut(
                orphans=report.orphans,
                moved=len(report.moved),
                vanished=report.vanished,
                failed=report.failed,
                kept=report.kept,
                trash_dir=str(trash_dir),
            )

    @router.get("/suggestions")
    async def list_suggestions(image_id: int, session: session_dep) -> list[SuggestionOut]:
        """List the converted prompts proposed for an image (SDXL, Midjourney, Flux)."""
        rows = await session.scalars(
            select(PromptSuggestion)
            .where(PromptSuggestion.image_id == image_id)
            .order_by(PromptSuggestion.target)
        )
        return [SuggestionOut.model_validate(r, from_attributes=True) for r in rows]

    @router.delete("/suggestions/{suggestion_id}", status_code=status.HTTP_204_NO_CONTENT)
    async def delete_suggestion(suggestion_id: int, session: session_dep) -> None:
        """Discard a proposal (the original prompt stays)."""
        result = await session.execute(
            delete(PromptSuggestion).where(PromptSuggestion.id == suggestion_id)
        )
        if result.rowcount == 0:  # type: ignore[attr-defined]
            raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown suggestion")

    @router.get("/{prompt_id}")
    async def get_prompt(prompt_id: int, session: session_dep) -> PromptOut:
        """Return one prompt with all parts and parameters."""
        detail = await prompt_detail(session, prompt_id)
        if detail is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown prompt")
        p = detail.prompt
        return PromptOut(
            id=p.id,
            effective_hash=p.effective_hash,
            effective=p.effective,
            core=p.core,
            starter=p.starter,
            ending=p.ending,
            negative=p.negative,
            source_path=p.source_path,
            format=p.format,
            favorite=detail.favorite,
            files=detail.files,
            images=detail.images,
            **_params(p),
        )

    async def _favorite(effective_hash: str, favorite: bool, session: AsyncSession) -> FavoriteOut:
        if not await set_favorite(session, effective_hash, favorite):
            raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown prompt text")
        return FavoriteOut(effective_hash=effective_hash, favorite=favorite)

    @router.put("/favorites/{effective_hash}", dependencies=guarded)
    async def add_favorite(effective_hash: str, session: session_dep) -> FavoriteOut:
        """Mark a prompt text as favorite."""
        return await _favorite(effective_hash, True, session)

    @router.delete("/favorites/{effective_hash}")
    async def remove_favorite(effective_hash: str, session: session_dep) -> FavoriteOut:
        """Remove a prompt text from the favorites."""
        return await _favorite(effective_hash, False, session)

    return router
