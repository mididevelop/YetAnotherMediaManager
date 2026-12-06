"""``/api/catalogs``: list, create, change, delete and switch catalogs; copy tag trees.

Every API response carries the header ``X-YAMM-Catalog`` (the database in use), so an
open browser tab notices that another one switched the catalog and reloads.
"""

import asyncio

from fastapi import APIRouter, HTTPException, Query, status

from yamm.apps.thumbnail_viewer.deps import AppState, StateDep
from yamm.apps.thumbnail_viewer.lifecycle import CatalogBusyError, switch_catalog
from yamm.apps.thumbnail_viewer.maintenance_api import local_now
from yamm.apps.thumbnail_viewer.schemas import (
    CatalogCreateIn,
    CatalogOut,
    CatalogPromptsOut,
    CatalogsOut,
    CatalogSwitchIn,
    CatalogUpdateIn,
    TagPreviewOut,
    TagTransferIn,
    TagTransferOut,
)
from yamm.apps.thumbnail_viewer.tag_transfer import preview_between, transfer_between
from yamm.apps.thumbnail_viewer.thumbnail_cache import drop_catalog
from yamm.backup import BackupError, create_backup, find_tools
from yamm.shared.catalogs import Catalog, CatalogError, CatalogManager
from yamm.shared.db_maintenance import next_maintenance
from yamm.shared.instance import InstanceLockedError

router = APIRouter(prefix="/api/catalogs", tags=["catalogs"])

#: response header naming the catalog in use
CATALOG_HEADER = "X-YAMM-Catalog"


def _manager(state: AppState) -> CatalogManager:
    if state.catalogs is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "catalogs are not configured")
    return state.catalogs


def _out(catalog: Catalog, state: AppState) -> CatalogOut:
    return CatalogOut(
        database=catalog.database,
        name=catalog.name,
        color=catalog.color,
        kind=catalog.kind,
        features=sorted(catalog.features),
        protect_files=catalog.protect_files,
        folder_split=catalog.folder_split,
        hotfolder=catalog.hotfolder,
        folder_limit=catalog.folder_limit,
        maintenance_days=catalog.maintenance_days,
        maintenance_hour=catalog.maintenance_hour,
        maintenance_at=catalog.maintenance_at,
        maintenance_result=catalog.maintenance_result,
        maintenance_next=next_maintenance(
            catalog.maintenance_at,
            catalog.maintenance_days,
            catalog.maintenance_hour,
            local_now(),
        )
        if state.settings.maintenance
        else None,
        hidden_dirs=list(catalog.hidden_dirs),
        variant_dirs=list(catalog.variant_dirs),
        default=catalog.default,
        active=catalog.database == state.catalog.database,
        created_at=catalog.created_at,
    )


async def _state(state: AppState) -> CatalogsOut:
    listed = await state.catalogs.list_catalogs() if state.catalogs else [state.catalog]
    return CatalogsOut(
        active=_out(state.catalog, state),
        catalogs=[_out(c, state) for c in listed],
        manageable=state.catalogs is not None,
    )


def _error(exc: CatalogError, code: int = status.HTTP_422_UNPROCESSABLE_CONTENT) -> HTTPException:
    return HTTPException(code, str(exc))


@router.get("")
async def catalogs(state: StateDep) -> CatalogsOut:
    """Return the catalog in use and all catalogs."""
    return await _state(state)


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_catalog(body: CatalogCreateIn, state: StateDep) -> CatalogsOut:
    """Create a catalog (a new database); optionally copy embeddings and switch to it."""
    manager = _manager(state)
    try:
        source = await manager.find(body.embeddings_from) if body.embeddings_from else None
        tags = await manager.find(body.tags_from) if body.tags_from else None
        catalog = await manager.create(
            body.name,
            color=body.color,
            kind=body.kind,
            protect_files=body.protect_files,
            folder_split=body.folder_split,
            hotfolder=body.hotfolder,
            folder_limit=body.folder_limit,
        )
    except CatalogError as exc:
        raise _error(exc) from exc
    if source is not None:
        await manager.copy_embeddings(source.database, catalog.database)
    if tags is not None:
        await transfer_between(manager, tags.database, catalog.database, body.tags_exclude)
    if body.switch:
        await _switch(state, catalog.database)
    return await _state(state)


@router.patch("/{database}")
async def update_catalog(database: str, body: CatalogUpdateIn, state: StateDep) -> CatalogsOut:
    """Change name, colour, type or options (file protection, folders, maintenance) of a catalog."""
    manager = _manager(state)
    try:
        catalog = await manager.update(
            database,
            name=body.name,
            color=body.color,
            kind=body.kind,
            protect_files=body.protect_files,
            folder_split=body.folder_split,
            hotfolder=body.hotfolder,
            folder_limit=body.folder_limit,
            maintenance_days=body.maintenance_days,
            maintenance_hour=body.maintenance_hour,
            hidden_dirs=body.hidden_dirs,
            variant_dirs=body.variant_dirs,
        )
    except CatalogError as exc:
        raise _error(exc) from exc
    if catalog.database == state.catalog.database:
        state.context.catalog = catalog
    return await _state(state)


@router.delete("/{database}")
async def delete_catalog(database: str, state: StateDep, backup: bool = Query(True)) -> CatalogsOut:
    """Delete a catalog that is not in use; a safety backup is written first."""
    manager = _manager(state)
    async with state.switching:
        if database == state.catalog.database:
            raise HTTPException(status.HTTP_409_CONFLICT, "switch to another catalog first")
        try:
            catalog = await manager.find(database)
            if catalog.default:
                raise CatalogError("the default catalog cannot be deleted")
            if backup:
                tools = await asyncio.to_thread(find_tools, state.settings.backup)
                await asyncio.to_thread(
                    create_backup,
                    tools,
                    manager.settings.settings_for(catalog.database),
                    state.settings.backup.options().directory,
                )
            await manager.delete(catalog.database)
            await asyncio.to_thread(drop_catalog, state.settings.cache_dir, catalog.database)
        except CatalogError as exc:
            raise _error(exc, status.HTTP_409_CONFLICT) from exc
        except BackupError as exc:
            detail = f"safety backup failed, nothing was deleted: {exc}"
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, detail) from exc
    return await _state(state)


@router.get("/{database}/prompts")
async def prompt_count(database: str, state: StateDep) -> CatalogPromptsOut:
    """Count the prompts stored in a catalog (asked before its type hides them)."""
    manager = _manager(state)
    try:
        catalog = await manager.find(database)
    except CatalogError as exc:
        raise _error(exc, status.HTTP_404_NOT_FOUND) from exc
    return CatalogPromptsOut(prompts=await manager.count_prompts(catalog.database))


@router.get("/{target}/tags-from/{source}")
async def tag_preview(target: str, source: str, state: StateDep) -> list[TagPreviewOut]:
    """List the tags of ``source`` and whether ``target`` has them already."""
    try:
        tags = await preview_between(_manager(state), source, target)
    except CatalogError as exc:
        raise _error(exc, status.HTTP_404_NOT_FOUND) from exc
    return [
        TagPreviewOut(
            path=t.tag.path,
            name=t.tag.name,
            depth=t.tag.depth,
            images=t.tag.images,
            exists=t.exists,
        )
        for t in tags
    ]


@router.post("/{target}/tags-from/{source}")
async def tag_transfer(
    target: str, source: str, body: TagTransferIn, state: StateDep
) -> TagTransferOut:
    """Copy the tags of ``source`` missing in ``target`` (additive, without ``exclude``)."""
    try:
        result = await transfer_between(_manager(state), source, target, body.exclude)
    except CatalogError as exc:
        raise _error(exc, status.HTTP_404_NOT_FOUND) from exc
    return TagTransferOut(
        created=result.created, existing=result.existing, excluded=result.excluded
    )


async def _switch(state: AppState, database: str) -> None:
    try:
        await switch_catalog(state, database)
    except InstanceLockedError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except CatalogBusyError as exc:
        raise _error(exc, status.HTTP_409_CONFLICT) from exc
    except CatalogError as exc:
        raise _error(exc, status.HTTP_404_NOT_FOUND) from exc


@router.post("/switch")
async def switch(body: CatalogSwitchIn, state: StateDep) -> CatalogsOut:
    """Switch the server to another catalog (refused while jobs run)."""
    _manager(state)
    await _switch(state, body.database)
    return await _state(state)
