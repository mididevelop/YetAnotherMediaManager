"""Upscale agent (``yamm-upscale-agent``): runs Upscayl for YAMM instances without a GPU.

The YAMM container cannot start the Windows ``upscayl-bin.exe`` nor reach the GPU via
Vulkan. This small FastAPI service runs natively in WSL next to the binary and executes
single upscale commands sent over HTTP (``<Upscaler> AgentUrl`` on the client side, e.g.
``http://host.docker.internal:8010``). Binary, models folder and GPU are the agent's own
(``<Upscaler>`` of its config); the client only chooses files, model, scale and format.
Both sides see the media at the same paths. Commands run one at a time (one GPU).
"""

import asyncio
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from pydantic import BaseModel, Field

from yamm.apps.upscaler.commands import OUTPUT_FORMATS, SCALES
from yamm.apps.upscaler.runner import UpscaleError, resolve_binary, run_upscale_async
from yamm.apps.upscaler.settings import UpscalerSettings
from yamm.shared.cli import friendly_errors
from yamm.shared.config import load_default_config, resolve_path
from yamm.shared.logging import configure_logging, get_logger

log = get_logger(__name__)

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8010


class AgentStatus(BaseModel):
    """Whether the agent can upscale, and its models and defaults."""

    available: bool
    reason: str | None
    models: list[str]
    model: str
    scale: int


class RunRequest(BaseModel):
    """One image to upscale (paths as seen by both sides)."""

    input_path: str
    output_path: str
    model: str
    scale: int = Field(4, ge=2, le=4)
    output_format: str = "png"
    tile_size: int | None = Field(None, ge=0)
    compression: int | None = Field(None, ge=0, le=100)
    tta: bool = False
    #: seconds; ``None``: no limit
    timeout: float | None = Field(None, gt=0)


class RunResponse(BaseModel):
    """Outcome of one run; ``ok`` when the binary succeeded and wrote the output."""

    returncode: int
    stdout: str
    stderr: str
    ok: bool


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


def create_app(settings: UpscalerSettings) -> FastAPI:
    """Create the agent app for the binary and models of ``settings``."""
    app = FastAPI(title="YAMM Upscale Agent")
    lock = asyncio.Lock()

    @app.get("/health")
    async def health() -> AgentStatus:
        """Return whether Upscayl can run here, with models and defaults."""
        return await asyncio.to_thread(agent_status, settings)

    @app.post("/run")
    async def run(body: RunRequest) -> RunResponse:
        """Upscale one image and wait for it (requests queue up: one GPU)."""
        if body.scale not in SCALES or body.output_format not in OUTPUT_FORMATS:
            return RunResponse(returncode=-1, stdout="", stderr="invalid scale/format", ok=False)
        overrides: dict[str, Any] = {
            "model": body.model,
            "scale": body.scale,
            "output_format": body.output_format,
            "tta": body.tta,
        }
        if body.tile_size is not None:
            overrides["tile_size"] = body.tile_size
        if body.compression is not None:
            overrides["compression"] = body.compression
        command = settings.command(Path(body.input_path), Path(body.output_path), **overrides)
        async with lock:
            try:
                result = await run_upscale_async(command, body.timeout)
            except UpscaleError as exc:
                return RunResponse(returncode=-1, stdout="", stderr=str(exc), ok=False)
        return RunResponse(
            returncode=result.returncode, stdout=result.stdout, stderr=result.stderr, ok=result.ok
        )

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
    uvicorn.run(
        create_app(settings),
        host=str(section.get("AgentHost", DEFAULT_HOST)),
        port=int(section.get("AgentPort", DEFAULT_PORT)),
    )
