"""Client of the upscale agent (:mod:`yamm.apps.upscaler.agent`) over HTTP.

The client uploads the input image and receives the result in the answer, so the agent
needs no access to YAMM's media folders: it may run on another computer (e.g. natively
on the Windows PC with the GPU) and see none of YAMM's paths. Uses only the standard
library (``urllib`` in a worker thread), so YAMM needs no HTTP client dependency for it.
"""

import asyncio
import json
import shutil
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any

from yamm.apps.upscaler.commands import UpscaleCommand
from yamm.apps.upscaler.runner import UpscaleError, UpscaleResult

#: seconds for the health check; a run waits for the image (plus this margin)
HEALTH_TIMEOUT = 5.0
RUN_MARGIN = 60.0
#: header carrying ``<Upscaler> AgentToken``
TOKEN_HEADER = "Authorization"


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
            raise UpscaleError(f"upscale agent {self.url} not reachable: {reason}") from exc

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
