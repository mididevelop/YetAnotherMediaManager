"""Client of the upscale agent (:mod:`yamm.apps.upscaler.agent`) over HTTP.

Uses only the standard library (``urllib`` in a worker thread), so YAMM needs no HTTP
client dependency for it.
"""

import asyncio
import json
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any

from yamm.apps.upscaler.commands import UpscaleCommand
from yamm.apps.upscaler.runner import UpscaleError, UpscaleResult

#: seconds for the health check; a run waits for the image (plus this margin)
HEALTH_TIMEOUT = 5.0
RUN_MARGIN = 30.0


PathMap = tuple[tuple[str, str], ...]


def map_path(path: str, path_map: PathMap) -> str:
    """Translate ``path`` into the agent's view: the longest matching folder prefix wins.

    ``path_map`` pairs a folder as YAMM sees it with the same folder as the agent sees
    it. Only whole folder names match (``/media`` does not match ``/media2``); a path
    outside every mapped folder stays as it is.
    """
    for local, remote in sorted(path_map, key=lambda pair: len(pair[0]), reverse=True):
        base = local.rstrip("/")
        if path == base or path.startswith(base + "/"):
            return remote.rstrip("/") + path[len(base) :]
    return path


@dataclass(frozen=True, slots=True)
class AgentClient:
    """Sends upscale commands to the agent at ``url`` (e.g. ``http://host:8010``).

    ``path_map`` translates file paths when the agent sees the media under other paths
    (``<Upscaler> AgentPathMap``).
    """

    url: str
    path_map: PathMap = ()

    def _call(self, path: str, body: dict[str, Any] | None, timeout: float | None) -> Any:
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(
            self.url.rstrip("/") + path,
            data=data,
            headers={"Content-Type": "application/json"},
            method="GET" if body is None else "POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return json.load(response)
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode(errors="replace")[:500]
            raise UpscaleError(f"upscale agent {self.url}: HTTP {exc.code} {detail}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            reason = getattr(exc, "reason", exc)
            raise UpscaleError(f"upscale agent {self.url} not reachable: {reason}") from exc

    def status(self) -> dict[str, Any]:
        """Return the agent's status (blocking); raise :class:`UpscaleError` if unreachable."""
        return self._call("/health", None, HEALTH_TIMEOUT)

    def run(self, command: UpscaleCommand, timeout: float | None) -> UpscaleResult:
        """Upscale one image on the agent (blocking)."""
        body = {
            "input_path": map_path(str(command.input_path), self.path_map),
            "output_path": map_path(str(command.output_path), self.path_map),
            "model": command.model,
            "scale": command.scale,
            "output_format": command.output_format,
            "tile_size": command.tile_size,
            "compression": command.compression,
            "tta": command.tta,
            "timeout": timeout,
        }
        wait = None if timeout is None else timeout + RUN_MARGIN
        answer = self._call("/run", body, wait)
        return UpscaleResult(
            command=command,
            returncode=int(answer["returncode"]),
            stdout=answer["stdout"],
            stderr=answer["stderr"],
        )

    async def run_async(self, command: UpscaleCommand, timeout: float | None) -> UpscaleResult:
        """Upscale one image on the agent without blocking the event loop."""
        return await asyncio.to_thread(self.run, command, timeout)
