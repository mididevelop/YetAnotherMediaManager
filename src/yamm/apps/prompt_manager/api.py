"""Prompt endpoints (``/api/prompts``), mounted by the app that owns the database session.

Importing sidecars is long-running and therefore a job of the hosting app; this router
only reads prompts and marks favorites.
"""

import asyncio
from collections.abc import AsyncIterator, Callable
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.prompt_manager.importer import explain_unlinked
from yamm.apps.prompt_manager.models import Prompt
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
    FavoriteOut,
    PromptGroupOut,
    PromptOut,
    PromptPageOut,
    PromptStatsOut,
    UnlinkedPageOut,
    UnlinkedPromptOut,
)

SessionFactory = Callable[[], AsyncIterator[AsyncSession]]


def _params(prompt: Prompt) -> dict[str, object]:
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


def create_router(get_session: SessionFactory) -> APIRouter:
    """Return the prompt router using the app's ``get_session`` dependency."""
    router = APIRouter(prefix="/api/prompts", tags=["prompts"])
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

    @router.put("/favorites/{effective_hash}")
    async def add_favorite(effective_hash: str, session: session_dep) -> FavoriteOut:
        """Mark a prompt text as favorite."""
        return await _favorite(effective_hash, True, session)

    @router.delete("/favorites/{effective_hash}")
    async def remove_favorite(effective_hash: str, session: session_dep) -> FavoriteOut:
        """Remove a prompt text from the favorites."""
        return await _favorite(effective_hash, False, session)

    return router
