"""Upscale agent (``yamm-upscale-agent``): runs Upscayl for YAMM instances without a GPU.

The YAMM container cannot start the Windows ``upscayl-bin.exe`` nor reach the GPU via
Vulkan. This small FastAPI service runs where the GPU is (natively on Windows, or in WSL
next to the binary) and upscales single images sent over HTTP (``<Upscaler> AgentUrl``
on the client side, e.g. ``http://host.docker.internal:8010`` or ``http://pc:8010``):
the client uploads the image, the agent answers with the result. It needs no access to
the client's media folders. Binary, models folder and GPU are the agent's own
(``<Upscaler>`` of its config); the client only chooses model, scale and format. Images
run one at a time (one GPU). With ``<Upscaler> AgentToken`` every request must carry
that token (``Authorization: Bearer …``).
"""

import asyncio
import hmac
import re
import shutil
import tempfile
from pathlib import Path
from typing import Annotated, Any

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel
from starlette.background import BackgroundTask

from yamm.apps.upscaler.commands import OUTPUT_FORMATS, SCALES
from yamm.apps.upscaler.remote import bearer
from yamm.apps.upscaler.runner import UpscaleError, resolve_binary, run_upscale_async
from yamm.apps.upscaler.settings import UpscalerSettings
from yamm.shared.cli import friendly_errors
from yamm.shared.config import load_default_config, resolve_path
from yamm.shared.logging import configure_logging, get_logger

log = get_logger(__name__)

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8010
#: largest accepted upload (bytes)
MAX_UPLOAD = 512 * 1024 * 1024
#: characters kept from the uploaded file name (safe on Windows and Linux)
_UNSAFE = re.compile(r"[^\w.\- ]")


class AgentStatus(BaseModel):
    """Whether the agent can upscale, and its models and defaults."""

    available: bool
    reason: str | None
    models: list[str]
    model: str
    scale: int


class RunFailure(BaseModel):
    """Answer (HTTP 422) when the binary failed or wrote nothing."""

    returncode: int
    stdout: str
    stderr: str


def agent_status(settings: UpscalerSettings) -> AgentStatus:
    """Check binary and models (blocking: touches the file system)."""
    defaults = settings.defaults
    models = settings.models()
    reason = None
    try:
        resolve_binary(defaults.binary)
    except UpscaleError as exc:
        reason = str(exc)
    if reason is None and models and defaults.model not in models:
        reason = f"model {defaults.model!r} not found in {defaults.models_dir}"
    return AgentStatus(
        available=reason is None,
        reason=reason,
        models=models or [defaults.model],
        model=defaults.model,
        scale=defaults.scale,
    )


def safe_name(name: str) -> str:
    """Return the uploaded file name without folders and characters Windows refuses."""
    base = name.replace("\\", "/").rsplit("/", 1)[-1]
    base = _UNSAFE.sub("_", base).strip(" .")[-100:]
    return base or "input"


async def _receive(request: Request, path: Path) -> Path:
    """Write the request body to ``path`` (at most :data:`MAX_UPLOAD` bytes)."""
    path.parent.mkdir(parents=True)
    size = 0
    with path.open("wb") as out:
        async for chunk in request.stream():
            size += len(chunk)
            if size > MAX_UPLOAD:
                raise HTTPException(413, f"image larger than {MAX_UPLOAD} bytes")
            out.write(chunk)
    if size == 0:
        raise HTTPException(422, "empty upload")
    return path


def create_app(settings: UpscalerSettings) -> FastAPI:
    """Create the agent app for the binary and models of ``settings``."""
    expected = bearer(settings.agent_token) if settings.agent_token else None

    def authorize(request: Request) -> None:
        if expected is None:
            return
        given = request.headers.get("authorization", "")
        if not hmac.compare_digest(given.encode(), expected.encode()):
            raise HTTPException(401, "invalid token")

    app = FastAPI(title="YAMM Upscale Agent", dependencies=[Depends(authorize)])
    lock = asyncio.Lock()

    @app.get("/health")
    async def health() -> AgentStatus:
        """Return whether Upscayl can run here, with models and defaults."""
        return await asyncio.to_thread(agent_status, settings)

    @app.post("/upscale", response_model=None)
    async def upscale(
        request: Request,
        name: str,
        model: Annotated[str, Query(pattern=r"^[\w.\-]+$")],
        scale: Annotated[int, Query(ge=2, le=4)] = 4,
        output_format: str = "png",
        tile_size: Annotated[int | None, Query(ge=0)] = None,
        compression: Annotated[int | None, Query(ge=0, le=100)] = None,
        tta: bool = False,
        timeout: Annotated[float | None, Query(gt=0)] = None,
    ) -> FileResponse | JSONResponse:
        """Upscale the image in the request body and answer with the result.

        Requests queue up (one GPU). A failed run answers 422 with the binary's output.
        """
        if scale not in SCALES or output_format not in OUTPUT_FORMATS:
            raise HTTPException(422, "invalid scale/format")
        overrides: dict[str, Any] = {
            "model": model,
            "scale": scale,
            "output_format": output_format,
            "tta": tta,
        }
        if tile_size is not None:
            overrides["tile_size"] = tile_size
        if compression is not None:
            overrides["compression"] = compression
        work = Path(tempfile.mkdtemp(prefix="yamm-upscale-"))
        cleanup = BackgroundTask(shutil.rmtree, work, ignore_errors=True)
        try:
            source = await _receive(request, work / "in" / safe_name(name))
            target = work / "out" / f"{source.stem}.{output_format}"
            command = settings.command(source, target, **overrides)
            async with lock:
                try:
                    result = await run_upscale_async(command, timeout)
                except UpscaleError as exc:
                    failure = RunFailure(returncode=-1, stdout="", stderr=str(exc))
                    return JSONResponse(failure.model_dump(), 422, background=cleanup)
        except BaseException:
            shutil.rmtree(work, ignore_errors=True)
            raise
        if not result.ok:
            failure = RunFailure(
                returncode=result.returncode or -1, stdout=result.stdout, stderr=result.stderr
            )
            return JSONResponse(failure.model_dump(), 422, background=cleanup)
        return FileResponse(target, media_type="application/octet-stream", background=cleanup)

    return app


@friendly_errors
def run() -> None:
    """Start the agent with ``<Upscaler>`` (``AgentHost``, ``AgentPort``) of the config."""
    import uvicorn

    config = load_default_config()
    log_dir = config.get("LogDir")
    configure_logging(
        config.get("LogLevel", "INFO"),
        resolve_path(config, log_dir) if log_dir else None,
        filename="upscale_agent.log",
    )
    section = config.get("Upscaler", {})
    settings = UpscalerSettings.from_config(config)
    status = agent_status(settings)
    if not status.available:
        log.warning("upscaling not available here: %s", status.reason)
    host = str(section.get("AgentHost", DEFAULT_HOST))
    if host not in {"127.0.0.1", "localhost", "::1"} and not settings.agent_token:
        log.warning("listening on %s without <Upscaler> AgentToken: anyone there may use it", host)
    uvicorn.run(
        create_app(settings),
        host=host,
        port=int(section.get("AgentPort", DEFAULT_PORT)),
    )
