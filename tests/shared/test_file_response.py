"""Large files are read only while the client listens."""

import asyncio
from collections.abc import Awaitable, Callable
from pathlib import Path

import httpx2
import pytest
from fastapi import FastAPI, Request, Response
from starlette.background import BackgroundTask
from starlette.types import Message, Scope

from yamm.shared.file_response import AbortableFileResponse

CHUNK = AbortableFileResponse.chunk_size
CHUNKS = 200


def _app(path: Path, done: list[str], middlewares: int) -> FastAPI:
    app = FastAPI()

    @app.get("/file")
    async def file() -> AbortableFileResponse:
        return AbortableFileResponse(path, background=BackgroundTask(done.append, "done"))

    async def passing(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        return await call_next(request)

    for _ in range(middlewares):
        app.middleware("http")(passing)
    return app


@pytest.fixture
def large(tmp_path: Path) -> Path:
    path = tmp_path / "clip.mp4"
    with path.open("wb") as file:
        file.truncate(CHUNKS * CHUNK)
    return path


@pytest.mark.parametrize("middlewares", [0, 2])
@pytest.mark.parametrize("headers", [[], [(b"range", b"bytes=0-")]])
async def test_reading_stops_when_the_client_hangs_up(
    large: Path, middlewares: int, headers: list[tuple[bytes, bytes]]
) -> None:
    """Like uvicorn: after the disconnect ``send`` returns without an error."""
    done: list[str] = []
    gone = asyncio.Event()
    asked = False
    bodies = 0

    async def receive() -> Message:
        nonlocal asked
        if not asked:
            asked = True
            return {"type": "http.request", "body": b"", "more_body": False}
        await gone.wait()
        return {"type": "http.disconnect"}

    async def send(message: Message) -> None:
        nonlocal bodies
        if message["type"] == "http.response.body":
            bodies += 1
            if bodies == 3:
                gone.set()
        await asyncio.sleep(0)

    scope: Scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": "/file",
        "raw_path": b"/file",
        "query_string": b"",
        "root_path": "",
        "headers": headers,
        "server": ("test", 80),
        "client": ("test", 1),
    }
    async with asyncio.timeout(10):
        await _app(large, done, middlewares)(scope, receive, send)
    assert 3 <= bodies < CHUNKS / 2
    assert done == ["done"]


@pytest.mark.parametrize("middlewares", [0, 2])
async def test_a_listening_client_gets_everything(tmp_path: Path, middlewares: int) -> None:
    path = tmp_path / "clip.mp4"
    content = bytes(range(256)) * 1024
    path.write_bytes(content)
    done: list[str] = []
    transport = httpx2.ASGITransport(app=_app(path, done, middlewares))
    async with httpx2.AsyncClient(transport=transport, base_url="http://test") as client:
        whole = await client.get("/file")
        part = await client.get("/file", headers={"Range": "bytes=100-99999"})
    assert (whole.status_code, whole.content) == (200, content)
    assert (part.status_code, part.content) == (206, content[100:100_000])
    assert done == ["done", "done"]


async def test_a_missing_file_is_still_an_error(tmp_path: Path) -> None:
    transport = httpx2.ASGITransport(app=_app(tmp_path / "gone.mp4", [], 0))
    async with httpx2.AsyncClient(transport=transport, base_url="http://test") as client:
        with pytest.raises(RuntimeError, match="does not exist"):
            await client.get("/file")
