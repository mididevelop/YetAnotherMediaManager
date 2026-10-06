"""Write endpoints must commit before the response is sent.

With FastAPI's default dependency scope ("request") the commit in ``get_session`` would run
after the response, so a client reloading right away could read the old state.
"""

from collections.abc import Iterable, Iterator

import pytest
from fastapi import FastAPI
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute, BaseRoute

from tests.db import UNUSED_DATABASE
from yamm.apps.duplicate_viewer import api as dv_api
from yamm.apps.duplicate_viewer.settings import DuplicateViewerSettings
from yamm.apps.thumbnail_viewer import api as tv_api
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.apps.upscaler import UpscalerSettings


def _api_routes(routes: Iterable[BaseRoute]) -> Iterator[APIRoute]:
    """All API routes, also those of included routers (nested in newer FastAPI versions)."""
    for route in routes:
        if isinstance(route, APIRoute):
            yield route
        elif (router := getattr(route, "original_router", None)) is not None:
            yield from _api_routes(router.routes)


def _session_dependencies(dependant: Dependant, get_session: object) -> Iterator[Dependant]:
    for sub in dependant.dependencies:
        if sub.call is get_session:
            yield sub
        yield from _session_dependencies(sub, get_session)


def _apps(tmp_path) -> list[tuple[FastAPI, object]]:  # noqa: ANN001
    thumbnails = tv_api.create_app(
        ThumbnailViewerSettings(
            database=UNUSED_DATABASE,
            cache_dir=tmp_path / "c1",
            upscaler=UpscalerSettings(output_dir=tmp_path / "up"),
        )
    )
    duplicates = dv_api.create_app(
        DuplicateViewerSettings(database=UNUSED_DATABASE, cache_dir=tmp_path / "c2")
    )
    return [(thumbnails, tv_api.get_session), (duplicates, dv_api.get_session)]


@pytest.mark.parametrize("index", [0, 1], ids=["thumbnail_viewer", "duplicate_viewer"])
def test_sessions_commit_before_the_response(index: int, tmp_path) -> None:  # noqa: ANN001
    app, get_session = _apps(tmp_path)[index]
    found = [
        (route.path, dep.scope)
        for route in _api_routes(app.routes)
        for dep in _session_dependencies(route.dependant, get_session)
    ]
    assert any(path.startswith("/api/prompts") for path, _ in found) or index == 1
    assert found and all(scope == "function" for _, scope in found), [
        f for f in found if f[1] != "function"
    ]
