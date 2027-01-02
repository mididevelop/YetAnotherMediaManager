"""Client of the upscale agent (:mod:`yamm.apps.upscaler.agent`) over HTTP.

The client uploads the input image and receives the result in the answer, so the agent
needs no access to YAMM's media folders: it may run on another computer (e.g. natively
on the Windows PC with the GPU) and see none of YAMM's paths. Uses only the standard
library (``urllib`` in a worker thread), so YAMM needs no HTTP client dependency for it.
"""

import asyncio
import base64
import json
import shutil
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from yamm.apps.upscaler.commands import UpscaleCommand
from yamm.apps.upscaler.runner import UpscaleError, UpscaleResult
from yamm.apps.upscaler.video import ProgressFn
from yamm.shared.logging import get_logger

log = get_logger(__name__)

#: seconds for the health check; a run waits for the image (plus this margin)
HEALTH_TIMEOUT = 5.0
RUN_MARGIN = 60.0
#: seconds per request of a video job (the upload and download may take a while)
VIDEO_TIMEOUT = 600.0
#: seconds between two looks at a running video job
VIDEO_POLL = 2.0
#: seconds a running video job may go without an answer of the agent before it fails
#: (Docker Desktop's way to the host stalls now and then for a minute)
VIDEO_STALL = 300.0
#: seconds for an answer of the image model (waiting for the GPU and loading included)
CHAT_TIMEOUT = 360.0
#: header carrying ``<Upscaler> AgentToken``
TOKEN_HEADER = "Authorization"


class AgentUnreachableError(UpscaleError):
    """The agent did not answer (no connection, or a timeout); it may come back."""


def bearer(token: str) -> str:
    """Return the value of the ``Authorization`` header for ``token``."""
    return f"Bearer {token}"


@dataclass(frozen=True, slots=True)
class AgentClient:
    """Sends images to the agent at ``url`` (e.g. ``http://pc:8010``) for upscaling.

    ``token`` is sent as bearer token when the agent requires one (``AgentToken``).
    """

    url: str
    token: str | None = field(default=None, repr=False)

    def _headers(self) -> dict[str, str]:
        return {TOKEN_HEADER: bearer(self.token)} if self.token else {}

    def _open(self, request: urllib.request.Request, timeout: float | None) -> Any:
        """Send ``request``; turn connection problems into :class:`UpscaleError`."""
        try:
            return urllib.request.urlopen(request, timeout=timeout)
        except urllib.error.HTTPError:
            raise
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            reason = getattr(exc, "reason", exc)
            raise AgentUnreachableError(
                f"upscale agent {self.url} not reachable: {reason}"
            ) from exc

    def _http_error(self, exc: urllib.error.HTTPError) -> UpscaleError:
        detail = exc.read().decode(errors="replace")[:500]
        if exc.code == 401:
            detail = "wrong or missing <Upscaler> AgentToken"
        elif exc.code == 404:
            detail = "agent too old (no /upscale): update it"
        return UpscaleError(f"upscale agent {self.url}: HTTP {exc.code} {detail}")

    def status(self) -> dict[str, Any]:
        """Return the agent's status (blocking); raise :class:`UpscaleError` if unreachable."""
        request = urllib.request.Request(self.url.rstrip("/") + "/health", headers=self._headers())
        try:
            with self._open(request, HEALTH_TIMEOUT) as response:
                return json.load(response)
        except urllib.error.HTTPError as exc:
            raise self._http_error(exc) from exc

    def run(self, command: UpscaleCommand, timeout: float | None) -> UpscaleResult:
        """Upscale one image on the agent and write the result to its output path.

        Only file, model, scale, format and tuning travel; binary, models folder and GPU
        are the agent's own. The result is written next to its final name first and
        renamed when complete, so a broken transfer leaves no half file behind.
        """
        source = command.input_path
        if not source.is_file():
            raise UpscaleError(f"input does not exist: {source}")
        params: dict[str, Any] = {
            "name": source.name,
            "model": command.model,
            "scale": command.scale,
            "output_format": command.output_format,
            "tta": str(command.tta).lower(),
        }
        if command.tile_size is not None:
            params["tile_size"] = command.tile_size
        if command.compression is not None:
            params["compression"] = command.compression
        if timeout is not None:
            params["timeout"] = timeout
        url = f"{self.url.rstrip('/')}/upscale?{urllib.parse.urlencode(params)}"
        wait = None if timeout is None else timeout + RUN_MARGIN
        output = command.output_path
        partial = output.with_name(output.name + ".part")
        with source.open("rb") as body:
            request = urllib.request.Request(
                url,
                data=body,
                method="POST",
                headers={
                    **self._headers(),
                    "Content-Type": "application/octet-stream",
                    "Content-Length": str(source.stat().st_size),
                },
            )
            try:
                with self._open(request, wait) as response:
                    output.parent.mkdir(parents=True, exist_ok=True)
                    try:
                        with partial.open("wb") as out:
                            shutil.copyfileobj(response, out)
                        partial.replace(output)
                    finally:
                        partial.unlink(missing_ok=True)
            except urllib.error.HTTPError as exc:
                return self._failed(command, exc)
            except (TimeoutError, OSError) as exc:
                raise UpscaleError(f"upscale agent {self.url}: transfer failed: {exc}") from exc
        return UpscaleResult(command=command, returncode=0, stdout="", stderr="")

    def _failed(self, command: UpscaleCommand, exc: urllib.error.HTTPError) -> UpscaleResult:
        """Turn the agent's answer for a failed binary into a result; raise otherwise."""
        if exc.code != 422:
            raise self._http_error(exc)
        try:
            answer = json.load(exc)
        except ValueError:
            answer = {}
        if not isinstance(answer, dict) or "returncode" not in answer:
            detail = answer.get("detail") if isinstance(answer, dict) else answer
            raise UpscaleError(f"upscale agent {self.url}: invalid request: {detail}")
        return UpscaleResult(
            command=command,
            returncode=int(answer["returncode"]) or -1,
            stdout=str(answer.get("stdout", "")),
            stderr=str(answer.get("stderr", "")),
        )

    async def run_async(self, command: UpscaleCommand, timeout: float | None) -> UpscaleResult:
        """Upscale one image on the agent without blocking the event loop."""
        return await asyncio.to_thread(self.run, command, timeout)

    def chat(
        self,
        text: str,
        image: bytes | None = None,
        *,
        max_tokens: int,
        temperature: float = 0.0,
        top_p: float = 1.0,
    ) -> tuple[str, int]:
        """Ask the agent's image model (blocking); return its answer and the token count.

        ``image``: PNG or JPEG data. Raises :class:`UpscaleError` when the agent is not
        reachable, its GPU is busy or the model fails.
        """
        body = {
            "text": text,
            "image": base64.b64encode(image).decode() if image is not None else None,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "top_p": top_p,
        }
        request = urllib.request.Request(
            self.url.rstrip("/") + "/chat",
            data=json.dumps(body).encode(),
            headers={**self._headers(), "Content-Type": "application/json"},
        )
        try:
            with self._open(request, CHAT_TIMEOUT) as response:
                answer = json.load(response)
            return str(answer["text"]), int(answer["tokens"])
        except urllib.error.HTTPError as exc:
            raise self._http_error(exc) from exc
        except (OSError, ValueError, LookupError, TypeError) as exc:
            raise UpscaleError(f"upscale agent {self.url}: no valid answer: {exc}") from exc

    def _video_url(self, task_id: str = "", suffix: str = "") -> str:
        base = f"{self.url.rstrip('/')}/videos"
        return f"{base}/{urllib.parse.quote(task_id)}{suffix}" if task_id else base

    def _video_request(
        self, request: urllib.request.Request, timeout: float = VIDEO_TIMEOUT
    ) -> Any:
        try:
            return self._open(request, timeout)
        except urllib.error.HTTPError as exc:
            if exc.code == 404 and request.get_method() == "POST":
                raise UpscaleError(
                    f"upscale agent {self.url}: too old for videos (no /videos): update it"
                ) from exc
            raise self._http_error(exc) from exc

    def submit_video(self, source: Path, factor: int) -> str:
        """Upload ``source`` to be upscaled by ``factor``; return the agent's task id."""
        query = urllib.parse.urlencode({"name": source.name, "factor": factor})
        with source.open("rb") as body:
            request = urllib.request.Request(
                f"{self._video_url()}?{query}",
                data=body,
                method="POST",
                headers={
                    **self._headers(),
                    "Content-Type": "application/octet-stream",
                    "Content-Length": str(source.stat().st_size),
                },
            )
            with self._video_request(request) as response:
                return str(json.load(response)["id"])

    def video_state(self, task_id: str) -> dict[str, Any]:
        """Return ``state``, ``fraction`` and ``error`` of a video task."""
        request = urllib.request.Request(self._video_url(task_id), headers=self._headers())
        with self._video_request(request, HEALTH_TIMEOUT * 6) as response:
            return json.load(response)

    def download_video(self, task_id: str, output: Path) -> None:
        """Write the finished video of a task to ``output`` (complete or not at all)."""
        request = urllib.request.Request(self._video_url(task_id, "/file"), headers=self._headers())
        partial = output.with_name(output.name + ".part")
        output.parent.mkdir(parents=True, exist_ok=True)
        try:
            with self._video_request(request) as response, partial.open("wb") as out:
                shutil.copyfileobj(response, out)
            partial.replace(output)
        except (TimeoutError, OSError) as exc:
            if isinstance(exc, UpscaleError):
                raise
            raise UpscaleError(f"upscale agent {self.url}: transfer failed: {exc}") from exc
        finally:
            partial.unlink(missing_ok=True)

    def cancel_video(self, task_id: str) -> None:
        """Stop a video task and let the agent forget it (errors are ignored)."""
        request = urllib.request.Request(
            self._video_url(task_id), method="DELETE", headers=self._headers()
        )
        try:
            with self._video_request(request, HEALTH_TIMEOUT):
                pass
        except UpscaleError:
            pass

    def upscale_video(
        self,
        source: Path,
        output: Path,
        factor: int,
        on_progress: ProgressFn,
        cancelled: threading.Event,
        poll: float = VIDEO_POLL,
        stall: float = VIDEO_STALL,
    ) -> None:
        """Upscale ``source`` on the agent into ``output`` (blocking).

        Uploads the video, follows the task until it is done and downloads the result.
        Raises :class:`UpscaleError` when it fails, ``cancelled`` is set or the agent gives
        no answer for ``stall`` seconds; the agent's task is stopped and forgotten then.
        A look that gets no answer is only repeated: the task goes on on the agent.
        """
        if not source.is_file():
            raise UpscaleError(f"input does not exist: {source}")
        task_id = self.submit_video(source, factor)
        fetched = False
        try:
            answered = time.monotonic()
            while not cancelled.wait(poll):
                try:
                    answer = self.video_state(task_id)
                except AgentUnreachableError as exc:
                    if time.monotonic() - answered > stall:
                        raise
                    log.warning("video %s: %s; trying again", source.name, exc)
                    continue
                answered = time.monotonic()
                on_progress(float(answer.get("fraction") or 0.0))
                if answer["state"] == "done":
                    self.download_video(task_id, output)
                    fetched = True
                    return
                if answer["state"] in {"failed", "cancelled"}:
                    raise UpscaleError(str(answer.get("error") or "video2x failed"))
            raise UpscaleError("cancelled")
        finally:
            if not fetched:
                self.cancel_video(task_id)
