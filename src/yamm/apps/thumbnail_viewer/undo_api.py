"""Endpoints of the undo history (``/api/catalog/undo``, :mod:`.undo`)."""

from collections.abc import Awaitable

from fastapi import APIRouter, HTTPException, Path, Query, status

from yamm.apps.thumbnail_viewer.deps import SessionDep
from yamm.apps.thumbnail_viewer.schemas import UndoEntryOut, UndoResultOut
from yamm.apps.thumbnail_viewer.undo import (
    UndoError,
    UndoNotFoundError,
    UndoResult,
    group_entry,
    history,
    undo,
)

router = APIRouter(prefix="/api/catalog/undo", tags=["undo"])


@router.get("")
async def list_entries(
    session: SessionDep, limit: int = Query(50, ge=1, le=200)
) -> list[UndoEntryOut]:
    """Return the newest changes that can be (or were) taken back, newest first."""
    return [
        UndoEntryOut(
            id=e.id,
            created_at=e.created_at,
            action=e.action,
            label=e.label,
            images=e.images,
            undone_at=e.undone_at,
            restored=(e.result or {}).get("restored"),
            skipped=(e.result or {}).get("skipped"),
        )
        for e in await history(session, limit)
    ]


async def _taken_back(undo_id: int, outcome: Awaitable[UndoResult]) -> UndoResultOut:
    try:
        result = await outcome
    except UndoNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except UndoError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    return UndoResultOut(
        id=undo_id,
        action=result.action,
        restored=result.restored,
        skipped=result.skipped,
        image_ids=result.image_ids,
    )


@router.post("/group/{group}")
async def undo_group(
    session: SessionDep,
    group: str = Path(max_length=64, pattern=r"^[A-Za-z0-9_-]+$"),
) -> UndoResultOut:
    """Take back the action the browser sent with ``undo_group`` (all its parts)."""
    try:
        undo_id = await group_entry(session, group)
    except UndoNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    return await _taken_back(undo_id, undo(session, undo_id))


@router.post("/{undo_id}")
async def undo_entry(undo_id: int, session: SessionDep) -> UndoResultOut:
    """Take back one entry of the history."""
    return await _taken_back(undo_id, undo(session, undo_id))
