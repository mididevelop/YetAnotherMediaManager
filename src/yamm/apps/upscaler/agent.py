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

Videos take minutes to hours, more than one request should wait: ``POST /videos``
stores the upload and queues a Video2X run (``<Upscaler> Video2xBinary``, see
:mod:`yamm.apps.upscaler.video`); the client follows it with ``GET /videos/{id}``,
fetches the result from ``GET /videos/{id}/file`` and stops or forgets it with
``DELETE /videos/{id}``. Images and videos share the GPU, one run at a time. Tasks
nobody fetched are dropped after :data:`VIDEO_KEEP` seconds.

With ``<Captions> LlamaModel`` the agent also answers the captioner's questions about
images (``POST /chat``, llama.cpp, see :mod:`yamm.apps.upscaler.llama`). They share the
GPU too: the model is unloaded before an upscale run, and a question that would have to
wait longer than :data:`CHAT_WAIT` seconds for the GPU is refused (503), YAMM then uses
its CPU.
"""

import asyncio
import contextlib
import hmac
import re
import shutil
import tempfile
import threading
import time
import uuid
from collections.abc import AsyncGenerator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask

from yamm.apps.upscaler.commands import OUTPUT_FORMATS, SCALES
from yamm.apps.upscaler.llama import ChatRequest, LlamaError, LlamaServer, LlamaSettings
from yamm.apps.upscaler.remote import bearer
from yamm.apps.upscaler.runner import UpscaleError, resolve_binary, run_upscale_async
from yamm.apps.upscaler.settings import UpscalerSettings
from yamm.apps.upscaler.video import FACTORS, Video2xCommand, run_video2x
from yamm.shared.cli import friendly_errors
from yamm.shared.config import load_default_config, resolve_path
from yamm.shared.logging import configure_logging, get_logger

log = get_logger(__name__)

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8010
#: largest accepted upload (bytes)
MAX_UPLOAD = 512 * 1024 * 1024
#: largest accepted video upload (bytes)
MAX_VIDEO_UPLOAD = 4 * 1024 * 1024 * 1024
#: seconds a finished video task waits to be fetched
VIDEO_KEEP = 24 * 3600
#: seconds a question to the image model waits for the GPU before it is refused
CHAT_WAIT = 30.0
#: largest image sent with a question (base64 characters)
MAX_CHAT_IMAGE = 32 * 1024 * 1024
#: characters kept from the uploaded file name (safe on Windows and Linux)
_UNSAFE = re.compile(r"[^\w.\- ]")


class VideoStatus(BaseModel):
    """Whether the agent can upscale videos (Video2X) and with which model."""

    available: bool
    reason: str | None
    model: str


class CaptionModelStatus(BaseModel):
    """Whether the agent can run the captioner's model (llama.cpp) and which one."""

    available: bool
    reason: str | None
    model: str


class AgentStatus(BaseModel):
    """Whether the agent can upscale, and its models and defaults."""

    available: bool
    reason: str | None
    models: list[str]
    model: str
    scale: int
    video: VideoStatus | None = None
    #: ``None``: not set up (``<Captions> LlamaModel``)
    captions: CaptionModelStatus | None = None


class ChatIn(BaseModel):
    """A question to the image model."""

    text: str = Field(min_length=1, max_length=100_000)
    #: PNG or JPEG, base64
    image: str | None = Field(default=None, max_length=MAX_CHAT_IMAGE)
    max_tokens: int = Field(default=160, ge=1, le=4096)
    temperature: float = Field(default=0.0, ge=0, le=2)
    top_p: float = Field(default=1.0, gt=0, le=1)


class ChatOut(BaseModel):
    """The model's answer and its number of tokens."""

    text: str
    tokens: int


type VideoState = Literal["queued", "running", "done", "failed", "cancelled"]


class VideoTaskOut(BaseModel):
    """State of a video task."""

    id: str
    state: VideoState
    fraction: float
    error: str | None


@dataclass(slots=True)
class VideoTask:
    """One video being upscaled; its files lie in ``work``."""

    id: str
    work: Path
    command: Video2xCommand
    state: VideoState = "queued"
    fraction: float = 0.0
    error: str | None = None
    cancelled: threading.Event = field(default_factory=threading.Event)
    finished_at: float | None = None

    def out(self) -> VideoTaskOut:
        """Return the task's state for the client."""
        return VideoTaskOut(id=self.id, state=self.state, fraction=self.fraction, error=self.error)


class RunFailure(BaseModel):
    """Answer (HTTP 422) when the binary failed or wrote nothing."""

    returncode: int
    stdout: str
    stderr: str


def caption_status(llama: LlamaSettings | None) -> CaptionModelStatus | None:
    """Check program and files of the image model (blocking); ``None``: not set up."""
    if llama is None:
        return None
    reason = llama.problem()
    return CaptionModelStatus(available=reason is None, reason=reason, model=llama.model)


def agent_status(settings: UpscalerSettings, llama: LlamaSettings | None = None) -> AgentStatus:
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
    video_reason = settings.video_problem()
    return AgentStatus(
        available=reason is None,
        reason=reason,
        models=models or [defaults.model],
        model=defaults.model,
        scale=defaults.scale,
        video=VideoStatus(
            available=video_reason is None,
            reason=video_reason,
            model=settings.video_command(Path(), Path(), FACTORS[0]).model,
        ),
        captions=caption_status(llama),
    )


def safe_name(name: str) -> str:
    """Return the uploaded file name without folders and characters Windows refuses."""
    base = name.replace("\\", "/").rsplit("/", 1)[-1]
    base = _UNSAFE.sub("_", base).strip(" .")[-100:]
    return base or "input"


async def _receive(request: Request, path: Path, limit: int = MAX_UPLOAD) -> Path:
    """Write the request body to ``path`` (at most ``limit`` bytes)."""
    path.parent.mkdir(parents=True)
    size = 0
    with path.open("wb") as out:
        async for chunk in request.stream():
            size += len(chunk)
            if size > limit:
                raise HTTPException(413, f"upload larger than {limit} bytes")
            out.write(chunk)
    if size == 0:
        raise HTTPException(422, "empty upload")
    return path


def create_app(settings: UpscalerSettings, llama: LlamaSettings | None = None) -> FastAPI:
    """Create the agent app for the binary and models of ``settings``.

    ``llama``: program and files of the captioner's model, if the agent runs it.
    """
    server = LlamaServer(llama) if llama is not None else None
    expected = bearer(settings.agent_token) if settings.agent_token else None

    def authorize(request: Request) -> None:
        if expected is None:
            return
        given = request.headers.get("authorization", "")
        if not hmac.compare_digest(given.encode(), expected.encode()):
            raise HTTPException(401, "invalid token")

    lock = asyncio.Lock()

    async def unload_when_idle(server: LlamaServer) -> None:
        while True:
            await asyncio.sleep(max(1.0, min(30.0, server.settings.idle / 4)))
            await asyncio.to_thread(server.stop_if_idle)

    @contextlib.asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncGenerator[None]:
        if server is None:
            yield
            return
        unloading = asyncio.create_task(unload_when_idle(server))
        try:
            yield
        finally:
            unloading.cancel()
            await asyncio.to_thread(server.stop)

    @contextlib.asynccontextmanager
    async def gpu() -> AsyncGenerator[None]:
        """Hold the GPU for an upscale run, without the image model in its memory."""
        async with lock:
            if server is not None:
                await asyncio.to_thread(server.stop)
            yield

    app = FastAPI(title="YAMM Upscale Agent", dependencies=[Depends(authorize)], lifespan=lifespan)

    @app.get("/health")
    async def health() -> AgentStatus:
        """Return whether Upscayl can run here, with models and defaults."""
        return await asyncio.to_thread(agent_status, settings, llama)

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
            async with gpu():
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

    @app.post("/chat")
    async def chat(body: ChatIn) -> ChatOut:
        """Answer a question with the image model (loaded on first use)."""
        if server is None:
            raise HTTPException(503, "no image model set up (<Captions> LlamaModel)")
        try:
            async with asyncio.timeout(CHAT_WAIT):
                await lock.acquire()
        except TimeoutError:
            raise HTTPException(503, "the GPU is busy") from None
        try:
            answer = await asyncio.to_thread(server.chat, ChatRequest(**body.model_dump()))
        except LlamaError as exc:
            log.warning("%s", exc)
            raise HTTPException(502, str(exc)) from exc
        finally:
            lock.release()
        return ChatOut(text=answer.text, tokens=answer.tokens)

    videos: dict[str, VideoTask] = {}

    def forget(task: VideoTask) -> None:
        videos.pop(task.id, None)
        shutil.rmtree(task.work, ignore_errors=True)

    def expire() -> None:
        now = time.monotonic()
        for task in list(videos.values()):
            if task.finished_at is not None and now - task.finished_at > VIDEO_KEEP:
                forget(task)

    def video_task(task_id: str) -> VideoTask:
        expire()
        if (task := videos.get(task_id)) is None:
            raise HTTPException(404, "unknown video task")
        return task

    async def process(task: VideoTask) -> None:
        def progress(fraction: float) -> None:
            task.fraction = fraction

        try:
            async with gpu():
                if task.cancelled.is_set():
                    return
                task.state = "running"
                await asyncio.to_thread(run_video2x, task.command, progress, task.cancelled)
        except UpscaleError as exc:
            if task.cancelled.is_set():
                task.state = "cancelled"
            else:
                task.state, task.error = "failed", str(exc)
                log.warning("video %s: %s", task.command.input_path.name, exc)
        else:
            task.state, task.fraction = "done", 1.0
            log.info("video %s upscaled", task.command.input_path.name)
        finally:
            task.finished_at = time.monotonic()
            if task.cancelled.is_set():
                forget(task)

    running: set[asyncio.Task[None]] = set()

    @app.post("/videos")
    async def submit_video(
        request: Request, name: str, factor: Annotated[int, Query(ge=2, le=4)]
    ) -> VideoTaskOut:
        """Store the video in the request body and queue it for Video2X."""
        if factor not in FACTORS:
            raise HTTPException(422, f"factor must be one of {FACTORS}")
        if reason := await asyncio.to_thread(settings.video_problem):
            raise HTTPException(503, reason)
        expire()
        work = Path(tempfile.mkdtemp(prefix="yamm-video-"))
        try:
            source = await _receive(request, work / "in" / safe_name(name), MAX_VIDEO_UPLOAD)
        except BaseException:
            shutil.rmtree(work, ignore_errors=True)
            raise
        command = settings.video_command(source, work / "out" / f"{source.stem}.mkv", factor)
        task = VideoTask(uuid.uuid4().hex, work, command)
        videos[task.id] = task
        job = asyncio.create_task(process(task))
        running.add(job)
        job.add_done_callback(running.discard)
        return task.out()

    @app.get("/videos/{task_id}")
    async def video_state(task_id: str) -> VideoTaskOut:
        """Return how far a video task is."""
        return video_task(task_id).out()

    @app.get("/videos/{task_id}/file", response_model=None)
    async def video_file(task_id: str) -> FileResponse:
        """Return the upscaled video; the task is forgotten afterwards."""
        task = video_task(task_id)
        if task.state != "done":
            raise HTTPException(409, f"video task is {task.state}")
        return FileResponse(
            task.command.output_path,
            media_type="application/octet-stream",
            background=BackgroundTask(forget, task),
        )

    @app.delete("/videos/{task_id}")
    async def cancel_video(task_id: str) -> VideoTaskOut:
        """Stop a queued or running task, or forget a finished one."""
        task = video_task(task_id)
        task.cancelled.set()
        if task.state in {"queued", "running"}:
            task.state = "cancelled"
        if task.finished_at is not None:
            forget(task)  # an active one is forgotten by ``process`` when it stops
        return task.out()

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
    llama = LlamaSettings.from_config(config)
    status = agent_status(settings, llama)
    if not status.available:
        log.warning("upscaling not available here: %s", status.reason)
    if status.captions is not None and not status.captions.available:
        log.warning("image model not available here: %s", status.captions.reason)
    host = str(section.get("AgentHost", DEFAULT_HOST))
    if host not in {"127.0.0.1", "localhost", "::1"} and not settings.agent_token:
        log.warning("listening on %s without <Upscaler> AgentToken: anyone there may use it", host)
    uvicorn.run(
        create_app(settings, llama),
        host=host,
        port=int(section.get("AgentPort", DEFAULT_PORT)),
    )
