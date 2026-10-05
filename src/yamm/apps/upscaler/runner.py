"""Execute :class:`UpscaleCommand` objects via ``subprocess`` (sync and asyncio)."""

import asyncio
import shutil
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from yamm.apps.upscaler.commands import UpscaleCommand
from yamm.shared.logging import get_logger

log = get_logger(__name__)


class UpscaleError(RuntimeError):
    """Raised when the upscaler binary cannot be started or times out."""


@dataclass(frozen=True, slots=True)
class UpscaleResult:
    """Outcome of an upscaling run."""

    command: UpscaleCommand
    returncode: int
    stdout: str
    stderr: str

    @property
    def ok(self) -> bool:
        """Return whether the binary exited successfully and wrote its output."""
        return self.returncode == 0 and self.command.output_path.exists()


def resolve_binary(binary: Path) -> Path:
    """Return the executable path, looking bare names up on ``PATH``."""
    if binary.parent != Path() or binary.is_file():
        if not binary.is_file():
            raise UpscaleError(f"upscaler binary not found: {binary}")
        return binary
    if (found := shutil.which(binary)) is None:
        raise UpscaleError(f"upscaler binary {binary} not found on PATH")
    return Path(found)


def windows_path(path: Path) -> str:
    """Translate a WSL path into a Windows path via ``wslpath -w``."""
    proc = subprocess.run(
        ["wslpath", "-w", str(path.absolute())], capture_output=True, text=True, check=False
    )
    if proc.returncode != 0:
        raise UpscaleError(f"wslpath failed for {path}: {proc.stderr.strip()}")
    return proc.stdout.strip()


def path_formatter(binary: Path) -> Callable[[Path], str]:
    """Return how paths must be rendered for ``binary`` (Windows ``.exe`` under WSL)."""
    if binary.suffix.lower() == ".exe" and shutil.which("wslpath") is not None:
        return windows_path
    return str


def _prepare(command: UpscaleCommand) -> list[str]:
    """Validate the environment and return the argument vector."""
    if not command.input_path.exists():
        raise UpscaleError(f"input does not exist: {command.input_path}")
    if command.models_dir is not None:
        param_file = command.models_dir / f"{command.model}.param"
        if not param_file.is_file():
            raise UpscaleError(f"model {command.model!r} not found in {command.models_dir}")
    command.output_path.parent.mkdir(parents=True, exist_ok=True)
    binary = resolve_binary(command.binary)
    args = command.to_args(path_formatter(binary))
    args[0] = str(binary)
    log.info("running upscaler: %s", " ".join(args))
    return args


def _finish(command: UpscaleCommand, returncode: int, stdout: str, stderr: str) -> UpscaleResult:
    """Wrap the process outcome and log failures."""
    result = UpscaleResult(command=command, returncode=returncode, stdout=stdout, stderr=stderr)
    if not result.ok:
        log.warning("upscaler failed (rc=%d): %s", returncode, stderr.strip())
    return result


def run_upscale(command: UpscaleCommand, timeout: float | None = None) -> UpscaleResult:
    """Run ``command`` synchronously and capture its result."""
    args = _prepare(command)
    try:
        proc = subprocess.run(args, capture_output=True, text=True, timeout=timeout, check=False)
    except subprocess.TimeoutExpired as exc:
        raise UpscaleError(f"upscaler timed out after {timeout}s") from exc
    return _finish(command, proc.returncode, proc.stdout, proc.stderr)


async def run_upscale_async(command: UpscaleCommand, timeout: float | None = None) -> UpscaleResult:
    """Run ``command`` without blocking the event loop (e.g. from FastAPI)."""
    args = _prepare(command)
    proc = await asyncio.create_subprocess_exec(
        *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
    )
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout)
    except TimeoutError as exc:
        proc.kill()
        await proc.wait()
        raise UpscaleError(f"upscaler timed out after {timeout}s") from exc
    assert proc.returncode is not None
    return _finish(
        command,
        proc.returncode,
        stdout.decode(errors="replace"),
        stderr.decode(errors="replace"),
    )
