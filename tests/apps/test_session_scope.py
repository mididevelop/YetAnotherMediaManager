"""Write endpoints must commit before the response is sent.

With FastAPI's default dependency scope ("request") the commit in ``get_session`` would run
after the response, so a client reloading right away could read the old state.
"""

from collections.abc import Iterable, Iterator

from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute, BaseRoute

from tests.db import UNUSED_DATABASE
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


def test_sessions_commit_before_the_response(tmp_path) -> None:  # noqa: ANN001
    app = tv_api.create_app(
        ThumbnailViewerSettings(
            database=UNUSED_DATABASE,
            cache_dir=tmp_path / "cache",
            upscaler=UpscalerSettings(output_dir=tmp_path / "up"),
        )
    )
    found = [
        (route.path, dep.scope)
        for route in _api_routes(app.routes)
        for dep in _session_dependencies(route.dependant, tv_api.get_session)
    ]
    # the hosted routers (prompts, duplicates) are covered too
    assert any(path.startswith("/api/prompts") for path, _ in found)
    assert any(path.startswith("/api/duplicates") for path, _ in found)
    assert all(scope == "function" for _, scope in found), [f for f in found if f[1] != "function"]
