"""Upscaler settings from the ``<Upscaler>`` config section."""

import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Self

from yamm.apps.upscaler.commands import UpscaleCommand, command_from_config
from yamm.apps.upscaler.remote import AgentClient
from yamm.apps.upscaler.runner import (
    UpscaleError,
    UpscaleResult,
    resolve_binary,
    run_upscale_async,
)
from yamm.apps.upscaler.video import (
    FACTORS,
    MAX_SIDE,
    SMALL_SIDE,
    ProgressFn,
    Video2xCommand,
    run_video2x,
    video2x_from_config,
)
from yamm.shared.config import PROJECT_ROOT, resolve_path
from yamm.shared.logging import get_logger

log = get_logger(__name__)

DEFAULT_OUTPUT_DIR = Path("var/upscaled")
DEFAULT_TIMEOUT = 600.0


@dataclass(frozen=True, slots=True)
class UpscalerSettings:
    """Binary/model defaults (``section``) plus where results go.

    ``section`` holds the raw ``<Upscaler>`` keys understood by
    :func:`~yamm.apps.upscaler.commands.command_from_config` and, for videos, by
    :func:`~yamm.apps.upscaler.video.video2x_from_config` (``Video2xBinary``,
    ``VideoModel``) plus ``VideoMaxSide``; ``OutputDir``, ``Timeout``
    (seconds per image), ``AgentUrl`` (run on the upscale agent instead of locally) and
    ``AgentToken`` (shared secret of client and agent) are read here.
    """

    section: dict[str, Any] = field(default_factory=dict)
    output_dir: Path = PROJECT_ROOT / DEFAULT_OUTPUT_DIR
    timeout: float | None = DEFAULT_TIMEOUT
    #: upscale agent (``yamm-upscale-agent``) running the binary; ``None``: run locally
    agent_url: str | None = None
    #: bearer token the agent requires and the client sends (``AgentToken``)
    agent_token: str | None = field(default=None, repr=False)

    @classmethod
    def from_config(cls, config: dict[str, Any]) -> Self:
        """Build settings from the full YAMM config."""
        section: dict[str, Any] = dict(config.get("Upscaler", {}))
        timeout = section.pop("Timeout", None)
        agent_url = section.pop("AgentUrl", None)
        agent_token = section.pop("AgentToken", None)
        if section.pop("AgentPathMap", None):
            log.warning("<Upscaler> AgentPathMap is obsolete and ignored: images travel over HTTP")
        for key in ("AgentHost", "AgentPort"):  # the agent's own listen address
            section.pop(key, None)
        return cls(
            section=section,
            output_dir=resolve_path(config, section.pop("OutputDir", DEFAULT_OUTPUT_DIR)),
            timeout=float(timeout) if timeout is not None else DEFAULT_TIMEOUT,
            agent_url=str(agent_url) if agent_url else None,
            agent_token=str(agent_token) if agent_token else None,
        )

    @property
    def agent(self) -> AgentClient | None:
        """Return the client of the configured upscale agent, if any."""
        return AgentClient(self.agent_url, self.agent_token) if self.agent_url else None

    async def run_async(self, command: UpscaleCommand, timeout: float | None) -> UpscaleResult:
        """Run one command on the agent if configured, else locally."""
        if (agent := self.agent) is not None:
            return await agent.run_async(command, timeout)
        return await run_upscale_async(command, timeout)

    def command(self, input_path: Path, output_path: Path, **overrides: Any) -> UpscaleCommand:
        """Return the command for one file (``overrides`` use dataclass field names)."""
        return command_from_config(self.section, input_path, output_path, **overrides)

    @property
    def defaults(self) -> UpscaleCommand:
        """Return the configured command template (paths are placeholders)."""
        return self.command(Path(), Path())

    def video_command(self, input_path: Path, output_path: Path, factor: int) -> Video2xCommand:
        """Return the Video2X call upscaling ``input_path`` by ``factor``."""
        return video2x_from_config(self.section, input_path, output_path, factor)

    @property
    def video_max_side(self) -> int:
        """Return the long side upscaled videos get (``VideoMaxSide``)."""
        return int(self.section.get("VideoMaxSide", MAX_SIDE))

    @property
    def video_sides(self) -> tuple[int, ...]:
        """Return the long sides offered for videos, largest first (the default first)."""
        top = self.video_max_side
        return tuple(sorted({top, *(s for s in (SMALL_SIDE,) if s < top)}, reverse=True))

    def video_problem(self) -> str | None:
        """Return why Video2X cannot run here (``None``: it can; blocking)."""
        try:
            resolve_binary(self.video_command(Path(), Path(), FACTORS[0]).binary)
        except UpscaleError as exc:
            return f"Video2X: {exc} (<Upscaler> Video2xBinary)"
        return None

    def run_video(
        self,
        source: Path,
        output: Path,
        factor: int,
        on_progress: ProgressFn,
        cancelled: threading.Event,
    ) -> None:
        """Upscale a video on the agent if configured, else locally (blocking)."""
        if (agent := self.agent) is not None:
            agent.upscale_video(source, output, factor, on_progress, cancelled)
        else:
            run_video2x(self.video_command(source, output, factor), on_progress, cancelled)

    def models(self) -> list[str]:
        """Return the models found in ``ModelsDir`` (empty if unknown)."""
        models_dir = self.defaults.models_dir
        if models_dir is None or not models_dir.is_dir():
            return []
        return sorted(p.stem for p in models_dir.glob("*.param"))
