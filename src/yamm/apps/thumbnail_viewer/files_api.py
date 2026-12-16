"""File manager endpoints of the folder view (``/api/files``).

Create folders, rename folders and move folders or image files below the media roots;
the catalog follows (:mod:`.moving`, the same code as ``yamm-relocate --move``). A move
runs as a catalog job, so it waits for imports and checks and they wait for it; it is
refused while upscales run (they write next to the originals). Nothing is overwritten,
media roots and the trash folder stay where they are, and a catalog with file protection
refuses all of it. An interrupted move is not resumed (the next try plans afresh).

Deleting a folder with everything in it (:mod:`.folder_deletion`) is a catalog job too:
its catalog images go into the trash with their sidecars, then the rest of the folder.

Converting PSD images into JPEG files (:mod:`.converting`) and repairing truncated
image files (:mod:`.repairing`) are catalog jobs too.

Splitting numbered folders (:mod:`.splitting`) works the same way: a preview, then a
catalog job that plans again when it starts. It is an option of each catalog
(``catalog_info.folder_split``, off by default).
"""

import asyncio
from dataclasses import dataclass
from pathlib import Path

from fastapi import APIRouter, HTTPException, status

from yamm.apps.thumbnail_viewer.converting import ConvertProgress, convert_images
from yamm.apps.thumbnail_viewer.deps import AppState, SessionDep, StateDep
from yamm.apps.thumbnail_viewer.folder_deletion import (
    FolderDeleteError,
    FolderDeleteProgress,
    delete_folder,
    folder_contents,
)
from yamm.apps.thumbnail_viewer.manage_api import (
    check_files_writable,
    drop_thumbnails_of,
    job_out,
    queue_analysis,
)
from yamm.apps.thumbnail_viewer.moving import Move, MoveError, plan_moves, preview, run_moves
from yamm.apps.thumbnail_viewer.relocate import RelocateError
from yamm.apps.thumbnail_viewer.repairing import RepairProgress, repair_images
from yamm.apps.thumbnail_viewer.schemas import (
    ConvertRequest,
    CreatedFolderOut,
    FolderCreate,
    FolderDeletePreviewOut,
    FolderDeleteRequest,
    JobOut,
    MovePreviewItem,
    MovePreviewOut,
    MoveRequest,
    RepairRequest,
    SplitFolderOut,
    SplitPreviewOut,
    SplitRequest,
)
from yamm.apps.thumbnail_viewer.splitting import (
    SplitError,
    SplitPlan,
    SplitProgress,
    numbered_folders,
    plan_split,
    run_split,
)
from yamm.shared.jobs import ACTIVE, Resumer
from yamm.shared.media_api import allowed_path
from yamm.shared.repair import RepairError, RepairMode

router = APIRouter(prefix="/api/files", tags=["file manager"])

FILE_MOVE = "file-move"
FOLDER_SPLIT = "folder-split"
FOLDER_DELETE = "folder-delete"
PSD_CONVERT = "psd-convert"
FILE_REPAIR = "file-repair"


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


def upscaling(state: AppState) -> bool:
    """Return whether upscales run (they write next to the originals)."""
    return any(j.status in ACTIVE for j in state.upscale_jobs.list())


def refuse_while_upscaling(state: AppState) -> None:
    """Refuse changing files while upscales run (409)."""
    if upscaling(state):
        raise HTTPException(
            status.HTTP_409_CONFLICT, "upscales are running: move files when they are done"
        )


def _check_source(state: AppState, source: Path) -> None:
    """Refuse a missing source, a media root (or a folder holding one) and the trash."""
    roots = [r.expanduser().resolve() for r in state.settings.media.roots]
    trash = state.settings.trash_dir.expanduser().resolve()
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


def _plan(state: AppState, body: MoveRequest) -> list[Move]:
    """Check the request and plan its moves (blocking), raising the matching HTTP error."""
    settings = state.settings
    media = settings.media
    if (body.target is None) == (body.name is None):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "give target or name")
    if not body.sources:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "nothing to move")
    trash = settings.trash_dir.expanduser().resolve()
    sources = [allowed_path(media, s) for s in body.sources]
    for source in sources:
        _check_source(state, source)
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
                sidecars=[s.name for s, _ in [*([m.partner] if m.partner else []), *m.sidecars]],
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
    refuse_while_upscaling(state)
    await asyncio.to_thread(_plan, state, body)  # refuse right away what cannot work
    params = body.model_dump()
    progress = MoveProgress()

    async def work() -> MoveProgress:
        if upscaling(state):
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


def _folder_to_delete(state: AppState, body: FolderDeleteRequest) -> Path:
    """Check the folder to delete (blocking), raising the matching HTTP error."""
    folder = allowed_path(state.settings.media, body.folder)
    _check_source(state, folder)
    if not folder.is_dir() or folder.is_symlink():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"no directory: {folder}")
    return folder


@router.post("/delete-folder/preview")
async def delete_folder_preview(
    body: FolderDeleteRequest, state: StateDep, session: SessionDep
) -> FolderDeletePreviewOut:
    """Count what deleting the folder would move into the trash; nothing changes."""
    check_files_writable(state)
    folder = await asyncio.to_thread(_folder_to_delete, state, body)
    contents = await folder_contents(session, folder)
    return FolderDeletePreviewOut(
        folder=str(folder),
        images=contents.images,
        files=contents.files,
        size=contents.size,
        folders=contents.folders,
        trash_dir=str(state.settings.trash_dir),
    )


@router.post("/delete-folder", status_code=status.HTTP_202_ACCEPTED)
async def delete_folder_job(body: FolderDeleteRequest, state: StateDep) -> JobOut:
    """Move the folder with everything in it into the trash folder (see :mod:`.folder_deletion`).

    Its catalog images leave the catalog (sidecars, prompt JSON and originals go with
    them); the job checks the folder again when it starts.
    """
    check_files_writable(state)
    refuse_while_upscaling(state)
    await asyncio.to_thread(_folder_to_delete, state, body)
    params = body.model_dump()
    progress = FolderDeleteProgress()

    async def work() -> FolderDeleteProgress:
        if upscaling(state):
            raise FolderDeleteError("upscales are running: delete folders when they are done")
        try:
            folder = await asyncio.to_thread(
                _folder_to_delete, state, FolderDeleteRequest.model_validate(params)
            )
        except HTTPException as exc:
            raise FolderDeleteError(str(exc.detail)) from exc
        return await delete_folder(
            state.session_factory,
            folder,
            state.settings.trash_dir,
            progress=progress,
            on_images=lambda ids: drop_thumbnails_of(state, ids),
        )

    return job_out(state.jobs.submit(FOLDER_DELETE, params, work, progress=progress))


def check_split_allowed(state: AppState) -> None:
    """Refuse splitting folders unless the catalog in use allows it (and its files).

    The option counts only where the catalog type offers splitting folders.
    """
    check_files_writable(state)
    if not state.catalog.splits_folders:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            f"catalog {state.catalog.name!r} does not split folders (catalog settings)",
        )


def _split_plan(state: AppState, body: SplitRequest) -> tuple[SplitPlan, list[str]]:
    """Check the request, plan the split (blocking) and list the numbered folders."""
    media = state.settings.media
    parent = allowed_path(media, body.parent)
    if not parent.is_dir():
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"no directory: {parent}")
    hotfolder = allowed_path(media, body.hotfolder) if body.hotfolder else None
    name = _name(body.name) if body.name else None
    try:
        plan = plan_split(parent, body.limit, name, hotfolder)
    except SplitError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    return plan, [str(f[2]) for f in numbered_folders(parent)]


@router.post("/split/preview")
async def split_preview(body: SplitRequest, state: StateDep) -> SplitPreviewOut:
    """Show how splitting the numbered folders of ``parent`` would leave them."""
    check_split_allowed(state)
    plan, numbered = await asyncio.to_thread(_split_plan, state, body)
    return SplitPreviewOut(
        name=plan.name,
        limit=plan.limit,
        numbered=numbered,
        folders=[
            SplitFolderOut(
                path=str(s.path), before=s.before, after=s.count, new=s.new, others=s.others
            )
            for s in plan.slots
        ],
        images=plan.images,
        groups=len(plan.transfers),
    )


@router.post("/split", status_code=status.HTTP_202_ACCEPTED)
async def split(body: SplitRequest, state: StateDep) -> JobOut:
    """Split the numbered folders of ``parent`` in the background (see :mod:`.splitting`)."""
    check_split_allowed(state)
    refuse_while_upscaling(state)
    await asyncio.to_thread(_split_plan, state, body)  # refuse right away what cannot work
    params = body.model_dump()
    progress = SplitProgress()

    async def work() -> SplitProgress:
        if upscaling(state):
            raise MoveError("upscales are running: move files when they are done")
        try:
            plan, _ = await asyncio.to_thread(
                _split_plan, state, SplitRequest.model_validate(params)
            )
        except HTTPException as exc:
            raise SplitError(str(exc.detail)) from exc
        return await run_split(
            state.session_factory, plan, delete_empty=params["delete_empty"], progress=progress
        )

    return job_out(state.jobs.submit(FOLDER_SPLIT, params, work, progress=progress))


@router.post("/convert", status_code=status.HTTP_202_ACCEPTED)
async def convert(body: ConvertRequest, state: StateDep) -> JobOut:
    """Convert the PSD files among these catalog images into JPEG files next to them.

    The images then show the JPEG (see :mod:`.converting`); other images are skipped.
    """
    check_files_writable(state)
    if not body.image_ids:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "no images given")
    params = body.model_dump()
    progress = ConvertProgress()
    trash = state.settings.trash_dir if body.trash else None

    async def work() -> ConvertProgress:
        return await convert_images(
            state.session_factory,
            params["image_ids"],
            trash_dir=trash,
            quality=params["quality"],
            progress=progress,
        )

    return job_out(state.jobs.submit(PSD_CONVERT, params, work, progress=progress))


@router.post("/repair", status_code=status.HTTP_202_ACCEPTED)
async def repair(body: RepairRequest, state: StateDep) -> JobOut:
    """Repair the truncated files among these catalog images (see :mod:`.repairing`).

    Each repaired file takes the old one's place, which goes into the trash folder;
    images without the mark "truncated" are skipped. Refused while upscales run (they
    read the files) and with file protection.
    """
    check_files_writable(state)
    refuse_while_upscaling(state)
    if not body.image_ids:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "no images given")
    params = body.model_dump()
    progress = RepairProgress()

    async def work() -> RepairProgress:
        if upscaling(state):
            raise RepairError("upscales are running: repair files when they are done")
        await repair_images(
            state.session_factory,
            params["image_ids"],
            RepairMode(params["mode"]),
            state.settings.trash_dir,
            progress=progress,
        )
        if progress.cropped:
            queue_analysis(state)  # the embeddings of cropped images were dropped
        return progress

    return job_out(state.jobs.submit(FILE_REPAIR, params, work, progress=progress))


def resumers() -> dict[str, Resumer]:
    """Fail interrupted moves instead of repeating them (the user looks and tries again)."""
    return {
        FILE_MOVE: lambda job: None,
        FOLDER_SPLIT: lambda job: None,
        FOLDER_DELETE: lambda job: None,
        PSD_CONVERT: lambda job: None,
        FILE_REPAIR: lambda job: None,
    }
