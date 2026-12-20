# The session parameter type (``Annotated[..., Depends(arg)]``) is built from the host's
# dependency at runtime, so it is no static type alias.
# pyright: reportInvalidTypeForm=false
"""Sidecars without catalog image (listed, trashed) and converted prompt proposals."""

import asyncio
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import delete, select

from yamm.apps.prompt_manager.cleanup import trash_orphans
from yamm.apps.prompt_manager.importer import explain_unlinked
from yamm.apps.prompt_manager.models import PromptSuggestion
from yamm.apps.prompt_manager.queries import unlinked_prompts
from yamm.apps.prompt_manager.schemas import (
    OrphanTrashIn,
    OrphanTrashOut,
    SuggestionOut,
    UnlinkedPageOut,
    UnlinkedPromptOut,
)
from yamm.shared.database import affected_rows


def add_sidecar_routes(
    router: APIRouter,
    session_dep: object,
    get_trash_dir: Callable[..., Path] | None,
    guarded: list[Any],
) -> None:
    """Add the routes of sidecars without image (trashed with ``get_trash_dir``), proposals.

    ``guarded`` are the dependencies of what moves files.
    """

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
        if affected_rows(result) == 0:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown suggestion")
