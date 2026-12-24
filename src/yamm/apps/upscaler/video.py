"""Upscale videos with Video2X (``video2x.exe``, Vulkan/ncnn; ``specs/videoskalierung.md``).

Video2X runs Real-ESRGAN over every frame on the GPU and writes a new video (audio and
subtitles copied). YAMM only brings small videos up to :data:`MAX_SIDE` pixels on the long
side: :func:`video_target` picks the smallest AI factor (2 or 4) that gets there and the
exact size the result is scaled down to afterwards. :class:`Video2xCommand` is the call
(pure, testable without the binary); :func:`run_video2x` runs it in a worker thread,
reports the progress Video2X prints (``frame=12/50``) and stops it when cancelled.
"""

import codecs
import io
import re
import subprocess
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from yamm.apps.upscaler.runner import UpscaleError, path_formatter, resolve_binary
from yamm.shared.logging import get_logger

log = get_logger(__name__)

#: long side of an upscaled video (``<Upscaler> VideoMaxSide``)
MAX_SIDE = 1280
#: the smaller long side offered as well: very small videos (300 px) lose less detail
SMALL_SIDE = 640
#: AI factors Video2X offers with the model, smallest first
FACTORS = (2, 4)
#: the only model offered: fast and made for drawings and animation
DEFAULT_MODEL = "realesr-animevideov3"
DEFAULT_BINARY = Path("video2x")
#: intermediate result: nearly lossless, YAMM encodes the final file
INTERMEDIATE_CRF = "12"
#: Video2X reports this when it wrote the whole video (its exit code is not reliable:
#: called from WSL it ends with 9 after a successful run)
SUCCESS_MARK = "processed successfully"
_PROGRESS = re.compile(r"frame=(\d+)/(\d+)")

type ProgressFn = Callable[[float], None]


@dataclass(frozen=True, slots=True)
class VideoTarget:
    """How a video is upscaled: the AI ``factor`` and the final size."""

    factor: int
    width: int
    height: int


def _even(value: float) -> int:
    """Round to the nearest even number (H.264 needs even sizes), at least 2."""
    return max(2, round(value / 2) * 2)


def video_target(width: int, height: int, max_side: int = MAX_SIDE) -> VideoTarget | None:
    """Return the factor and final size of a ``width`` × ``height`` video.

    The long side becomes ``max_side`` (or what the largest factor reaches), the aspect
    ratio stays. ``None`` when the video is that large already.
    """
    if width <= 0 or height <= 0:
        raise ValueError(f"invalid video size {width}x{height}")
    long = max(width, height)
    if long >= max_side:
        return None
    factor = next((f for f in FACTORS if long * f >= max_side), FACTORS[-1])
    scale = min(factor, max_side / long)  # below the factor: scaled down afterwards
    return VideoTarget(factor, _even(width * scale), _even(height * scale))


@dataclass(frozen=True, slots=True)
class Video2xCommand:
    """One Video2X run: ``input_path`` upscaled by ``factor`` into ``output_path``."""

    input_path: Path
    output_path: Path
    factor: int
    binary: Path = DEFAULT_BINARY
    model: str = DEFAULT_MODEL
    gpu_id: int = 0
    extra_args: tuple[str, ...] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        """Validate the factor before the binary sees it."""
        if self.factor not in FACTORS:
            raise ValueError(f"factor must be one of {FACTORS}, got {self.factor}")

    def to_args(self, path_str: Callable[[Path], str] = str) -> list[str]:
        """Build the argument vector (``path_str`` renders paths, e.g. for Windows)."""
        return [
            str(self.binary),
            "-i", path_str(self.input_path),
            "-o", path_str(self.output_path),
            "-p", "realesrgan",
            "--realesrgan-model", self.model,
            "-s", str(self.factor),
            "-d", str(self.gpu_id),
            "-c", "libx264",
            "-e", f"crf={INTERMEDIATE_CRF}",
            "-e", "preset=veryfast",
            *self.extra_args,
        ]  # fmt: skip


def video2x_from_config(
    section: dict[str, Any], input_path: Path, output_path: Path, factor: int
) -> Video2xCommand:
    """Build a command from ``<Upscaler>`` (``Video2xBinary``, ``VideoModel``, ``GpuId``)."""
    params: dict[str, Any] = {}
    if (binary := section.get("Video2xBinary")) is not None:
        params["binary"] = Path(binary)
    if (model := section.get("VideoModel")) is not None:
        params["model"] = str(model)
    if (gpu := section.get("GpuId")) is not None:
        params["gpu_id"] = int(gpu)
    return Video2xCommand(input_path, output_path, factor, **params)


def parse_progress(text: str) -> float | None:
    """Return the share of frames done from the last ``frame=n/total`` in ``text``."""
    found = _PROGRESS.findall(text)
    if not found:
        return None
    done, total = (int(n) for n in found[-1])
    return min(1.0, done / total) if total else None


def run_video2x(
    command: Video2xCommand,
    on_progress: ProgressFn = lambda _fraction: None,
    cancelled: threading.Event | None = None,
) -> None:
    """Run ``command`` (blocking; call it in a worker thread).

    Raises :class:`UpscaleError` when Video2X fails, writes nothing or ``cancelled`` is
    set (the process is killed then).
    """
    if not command.input_path.is_file():
        raise UpscaleError(f"input does not exist: {command.input_path}")
    binary = resolve_binary(command.binary)
    args = command.to_args(path_formatter(binary))
    args[0] = str(binary)
    command.output_path.parent.mkdir(parents=True, exist_ok=True)
    log.info("running video2x: %s", " ".join(args))
    output: list[str] = []
    decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
    tail = ""
    with subprocess.Popen(
        args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT
    ) as proc:
        stdout = proc.stdout
        assert isinstance(stdout, io.BufferedReader)
        if cancelled is not None:
            threading.Thread(target=_stop_when, args=(proc, cancelled), daemon=True).start()
        # read1: whatever is there, the progress line comes without a line end
        while raw := stdout.read1(4096):
            chunk = decoder.decode(raw)
            output.append(chunk)
            tail = (tail + chunk)[-200:]  # a progress mark may span two chunks
            if (fraction := parse_progress(tail)) is not None:
                on_progress(fraction)
        returncode = proc.wait()
    if cancelled is not None and cancelled.is_set():
        command.output_path.unlink(missing_ok=True)
        raise UpscaleError("cancelled")
    text = "".join(output)
    if not command.output_path.is_file() or (returncode != 0 and SUCCESS_MARK not in text):
        lines = [line.strip() for line in re.split(r"[\r\n]+", text) if line.strip()]
        reason = next((ln for ln in reversed(lines) if "error" in ln.lower()), None)
        command.output_path.unlink(missing_ok=True)
        raise UpscaleError(
            f"video2x failed (exit code {returncode}): {reason or (lines or ['no output'])[-1]}"
        )


def _stop_when(proc: subprocess.Popen[str], cancelled: threading.Event) -> None:
    """Kill ``proc`` once ``cancelled`` is set (until it ends by itself)."""
    while proc.poll() is None:
        if cancelled.wait(0.5):
            proc.kill()
            return
