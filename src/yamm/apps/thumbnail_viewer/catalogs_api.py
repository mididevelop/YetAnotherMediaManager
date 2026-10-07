"""``/api/catalogs``: list, create, change, delete and switch catalogs.

Every API response carries the header ``X-YAMM-Catalog`` (the database in use), so an
open browser tab notices that another one switched the catalog and reloads.
"""

import asyncio

from fastapi import APIRouter, HTTPException, Query, status

from yamm.apps.thumbnail_viewer.deps import AppState, StateDep
from yamm.apps.thumbnail_viewer.lifecycle import CatalogBusyError, switch_catalog
from yamm.apps.thumbnail_viewer.schemas import (
    CatalogCreateIn,
    CatalogOut,
    CatalogsOut,
    CatalogSwitchIn,
    CatalogUpdateIn,
)
from yamm.backup import BackupError, create_backup, find_tools
from yamm.shared.catalogs import Catalog, CatalogError, CatalogManager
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
        protect_files=catalog.protect_files,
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
        catalog = await manager.create(
            body.name, color=body.color, protect_files=body.protect_files
        )
    except CatalogError as exc:
        raise _error(exc) from exc
    if source is not None:
        await manager.copy_embeddings(source.database, catalog.database)
    if body.switch:
        await _switch(state, catalog.database)
    return await _state(state)


@router.patch("/{database}")
async def update_catalog(database: str, body: CatalogUpdateIn, state: StateDep) -> CatalogsOut:
    """Change name, colour or file protection of a catalog."""
    manager = _manager(state)
    try:
        catalog = await manager.update(
            database, name=body.name, color=body.color, protect_files=body.protect_files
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
        except CatalogError as exc:
            raise _error(exc, status.HTTP_409_CONFLICT) from exc
        except BackupError as exc:
            detail = f"safety backup failed, nothing was deleted: {exc}"
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, detail) from exc
    return await _state(state)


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
