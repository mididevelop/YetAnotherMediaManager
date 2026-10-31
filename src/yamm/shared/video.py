"""Video files: metadata and poster frames (PyAV, optional extra ``video``)."""

import importlib.util
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from PIL import Image

VIDEO_MISSING = "video dependencies missing, run: uv sync --extra video"

# The poster frame lies this far into the video; the first frame is often black.
POSTER_POSITION = 0.1


class VideoError(OSError):
    """A video file that cannot be read (or PyAV is not installed)."""


@dataclass(frozen=True, slots=True)
class VideoMeta:
    """Container metadata of a video file."""

    width: int | None
    height: int | None
    duration: float | None
    created_at: datetime | None


def video_installed() -> bool:
    """Whether PyAV is importable (the ``video`` extra)."""
    return importlib.util.find_spec("av") is not None


def _creation_time(raw: str | None) -> datetime | None:
    """Parse the container's ``creation_time`` tag as naive local time."""
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.year < 1990:  # unset tags come as 1970 or 0001
        return None
    return parsed.astimezone().replace(tzinfo=None, microsecond=0)


def probe(path: Path) -> VideoMeta:
    """Read size, duration and creation time of ``path`` (blocking)."""
    if not video_installed():
        raise VideoError(VIDEO_MISSING)
    import av  # noqa: PLC0415 - optional extra

    try:
        with av.open(str(path)) as container:
            stream = next((s for s in container.streams if s.type == "video"), None)
            if stream is None:
                raise VideoError(f"no video stream: {path.name}")
            seconds = container.duration / av.time_base if container.duration else None
            return VideoMeta(
                stream.codec_context.width or None,
                stream.codec_context.height or None,
                seconds,
                _creation_time(container.metadata.get("creation_time")),
            )
    except av.error.FFmpegError as exc:
        raise VideoError(f"{type(exc).__name__}: {exc}") from exc


def poster_frame(path: Path) -> Image.Image:
    """Return a frame about a tenth into the video, the first one if seeking fails."""
    if not video_installed():
        raise VideoError(VIDEO_MISSING)
    import av  # noqa: PLC0415 - optional extra

    try:
        with av.open(str(path)) as container:
            stream = next((s for s in container.streams if s.type == "video"), None)
            if stream is None:
                raise VideoError(f"no video stream: {path.name}")
            target = 0.0
            if container.duration:
                target = container.duration / av.time_base * POSTER_POSITION
                try:
                    container.seek(int(target * av.time_base))
                except av.error.FFmpegError:
                    container.seek(0)
            poster = None
            # the seek lands on the keyframe before the target: decode on up to it
            for frame in container.decode(stream):
                poster = frame
                if frame.time is None or frame.time >= target:
                    break
            if poster is not None:
                return poster.to_image()
    except av.error.FFmpegError as exc:
        raise VideoError(f"{type(exc).__name__}: {exc}") from exc
    raise VideoError(f"no frame to decode: {path.name}")
