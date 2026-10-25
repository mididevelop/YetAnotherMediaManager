"""File manager endpoints of the folder view (``/api/files``).

Create folders, rename folders and move folders or image files below the media roots;
the catalog follows (:mod:`.moving`, the same code as ``yamm-relocate --move``). A move
runs as a catalog job, so it waits for imports and checks and they wait for it; it is
refused while upscales run (they write next to the originals). Nothing is overwritten,
media roots and the trash folder stay where they are, and a catalog with file protection
refuses all of it. An interrupted move is not resumed (the next try plans afresh).
"""

import asyncio
from dataclasses import dataclass

from fastapi import APIRouter, HTTPException, status

from yamm.apps.thumbnail_viewer.deps import AppState, StateDep
from yamm.apps.thumbnail_viewer.manage_api import check_files_writable, job_out
from yamm.apps.thumbnail_viewer.moving import Move, MoveError, plan_moves, preview, run_moves
from yamm.apps.thumbnail_viewer.relocate import RelocateError
from yamm.apps.thumbnail_viewer.schemas import (
    CreatedFolderOut,
    FolderCreate,
    JobOut,
    MovePreviewItem,
    MovePreviewOut,
    MoveRequest,
)
from yamm.shared.jobs import ACTIVE, Resumer
from yamm.shared.media_api import allowed_path

router = APIRouter(prefix="/api/files", tags=["file manager"])

FILE_MOVE = "file-move"


@dataclass(slots=True)
class MoveProgress:
    """Moves done so far and the catalog images they took along."""

    total: int = 0
    done: int = 0
    images: int = 0
    prompts: int = 0
    sidecars: int = 0


def _name(name: str) -> str:
    """Return ``name`` as a single folder name or raise 422."""
    name = name.strip()
    if not name or name in {".", ".."} or "/" in name or "\\" in name or len(name) > 255:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"no valid name: {name!r}")
    return name


def _upscaling(state: AppState) -> bool:
    return any(j.status in ACTIVE for j in state.upscale_jobs.list())


def _refuse_while_upscaling(state: AppState) -> None:
    if _upscaling(state):
        raise HTTPException(
            status.HTTP_409_CONFLICT, "upscales are running: move files when they are done"
        )


def _plan(state: AppState, body: MoveRequest) -> list[Move]:
    """Check the request and plan its moves (blocking), raising the matching HTTP error."""
    settings = state.settings
    media = settings.media
    if (body.target is None) == (body.name is None):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "give target or name")
    if not body.sources:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "nothing to move")
    roots = [r.expanduser().resolve() for r in media.roots]
    trash = settings.trash_dir.expanduser().resolve()
    sources = [allowed_path(media, s) for s in body.sources]
    for source in sources:
        if not source.exists():
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"{source} does not exist")
        if any(root.is_relative_to(source) for root in roots):
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, f"{source} is or holds a media root"
            )
        if trash.is_relative_to(source) or source.is_relative_to(trash):
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, f"{source}: the trash folder stays"
            )
    if body.name is not None:
        if len(sources) != 1 or not sources[0].is_dir():
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, "only a single folder can be renamed"
            )
        target = sources[0].parent / _name(body.name)
        if target.exists():  # plan_moves would move the folder into it
            raise HTTPException(status.HTTP_409_CONFLICT, f"{target} exists already")
    else:
        assert body.target is not None
        target = allowed_path(media, body.target)
        if not target.is_dir():
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"no directory: {target}")
        if target.is_relative_to(trash):
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "delete images instead of moving them into the trash folder",
            )
    try:
        return plan_moves(sources, target)
    except MoveError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc


@router.post("/folder", status_code=status.HTTP_201_CREATED)
async def create_folder(body: FolderCreate, state: StateDep) -> CreatedFolderOut:
    """Create an empty folder inside ``parent`` (below the media roots)."""
    check_files_writable(state)
    parent = allowed_path(state.settings.media, body.parent)
    if not await asyncio.to_thread(parent.is_dir):
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"no directory: {parent}")
    folder = parent / _name(body.name)
    try:
        await asyncio.to_thread(folder.mkdir)
    except FileExistsError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, f"{folder} exists already") from exc
    except OSError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    return CreatedFolderOut(path=str(folder))


@router.post("/move/preview")
async def move_preview(body: MoveRequest, state: StateDep) -> MovePreviewOut:
    """Show where each source goes and what the catalog takes along; nothing changes."""
    check_files_writable(state)
    moves = await asyncio.to_thread(_plan, state, body)
    try:
        reports = await preview(state.session_factory, moves)
    except RelocateError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    return MovePreviewOut(
        moves=[
            MovePreviewItem(
                source=str(m.source),
                target=str(m.target),
                file=m.file,
                sidecars=[s.name for s, _ in m.sidecars],
                images=r.images,
                prompts=r.prompts,
            )
            for m, r in zip(moves, reports, strict=True)
        ]
    )


@router.post("/move", status_code=status.HTTP_202_ACCEPTED)
async def move(body: MoveRequest, state: StateDep) -> JobOut:
    """Move (or with ``name`` rename) folders and image files, then their catalog paths.

    The job plans again when it starts, so an import queued before it is taken into
    account; it stops at the first failure (the moves before it stay done).
    """
    check_files_writable(state)
    _refuse_while_upscaling(state)
    await asyncio.to_thread(_plan, state, body)  # refuse right away what cannot work
    params = body.model_dump()
    progress = MoveProgress()

    async def work() -> MoveProgress:
        if _upscaling(state):
            raise MoveError("upscales are running: move files when they are done")
        try:
            moves = await asyncio.to_thread(_plan, state, MoveRequest.model_validate(params))
        except HTTPException as exc:
            raise MoveError(str(exc.detail)) from exc
        progress.total = len(moves)
        for one in moves:
            (report,) = await run_moves(state.session_factory, [one])
            progress.done += 1
            progress.images += report.images
            progress.prompts += report.prompts
            progress.sidecars += len(one.sidecars)
        return progress

    return job_out(state.jobs.submit(FILE_MOVE, params, work, progress=progress))


def resumers() -> dict[str, Resumer]:
    """Fail interrupted moves instead of repeating them (the user looks and tries again)."""
    return {FILE_MOVE: lambda job: None}
