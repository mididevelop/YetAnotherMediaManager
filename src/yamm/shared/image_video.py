"""Videos from images: an image sequence as a browser-playable MP4 (``specs/bildvideo.md``).

Every image becomes one frame (H.264, ``yuv420p``, no sound). The frames are encoded one
after the other, so a sequence of thousands of images needs no more memory than one image.
PyAV comes with the optional extra ``video``; the pure helpers work without it.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from fractions import Fraction
from pathlib import Path
from typing import Final

from PIL import Image, ImageOps

from yamm.shared.video import CRF, PRESET, VIDEO_MISSING, VideoError, video_installed

#: longest edge of a video; larger videos are scaled down (browsers and H.264 levels)
MAX_LONG_EDGE: Final = 3840
#: frame rates a sequence may have
MIN_FPS: Final = 1
MAX_FPS: Final = 60
#: how often a sequence may run in one video
MAX_REPEAT: Final = 20
#: frame rate of a video whose images stand for whole seconds ("Sekunden pro Bild"):
#: an image is held for several equal frames, so its time can be set in half seconds
HOLD_FPS: Final = 2
#: longest time one image may stand, in seconds
MAX_SECONDS_PER_IMAGE: Final = 60

type Loader = Callable[[Path], Image.Image]
#: frames written so far and the name of the image of the last one
type FrameProgressFn = Callable[[int, str], None]
type CheckFn = Callable[[], None]


class VideoSize(StrEnum):
    """The size of a video: like its first image, or a fixed short edge."""

    FIRST = "first"
    HD = "720"
    FULL_HD = "1080"
    UHD = "2160"


@dataclass(frozen=True, slots=True)
class SequenceSpec:
    """What :func:`encode_sequence` writes."""

    #: one path per frame, already in frame order (repetitions included)
    frames: Sequence[Path]
    fps: int
    #: width and height, both even
    size: tuple[int, int]
    #: opens an image as RGB, upright and unscaled (:func:`load_image`)
    loader: Loader = field(default_factory=lambda: load_image)


@dataclass(frozen=True, slots=True)
class SequenceResult:
    """What :func:`encode_sequence` wrote."""

    frames: int
    seconds: float
    #: names of images that could not be read (replaced by the frame before them)
    unreadable: list[str]


def frame_order(count: int, repeat: int = 1, *, pingpong: bool = False, hold: int = 1) -> list[int]:
    """Return the image indices of the frames of a sequence of ``count`` images.

    ``pingpong`` runs forwards and back without showing the ends twice (``a b c d c b``),
    so that the repeated or looped video goes on seamlessly; ``repeat`` chains the run;
    ``hold`` gives every image that many equal frames (``a a b b`` for 2).
    """
    if count < 1:
        raise ValueError("a sequence needs at least one image")
    if not 1 <= repeat <= MAX_REPEAT:
        raise ValueError(f"repeat must be 1..{MAX_REPEAT}")
    if not 1 <= hold <= MAX_SECONDS_PER_IMAGE * HOLD_FPS:
        raise ValueError(f"hold must be 1..{MAX_SECONDS_PER_IMAGE * HOLD_FPS}")
    run = list(range(count))
    if pingpong:
        run += list(range(count - 2, 0, -1))
    return [index for index in run for _ in range(hold)] * repeat


def hold_frames(seconds_per_image: float) -> int:
    """Return the frames at :data:`HOLD_FPS` that show an image ``seconds_per_image`` long."""
    frames = round(seconds_per_image * HOLD_FPS)
    if not 1 <= frames <= MAX_SECONDS_PER_IMAGE * HOLD_FPS:
        raise ValueError(f"an image stands 1/{HOLD_FPS}..{MAX_SECONDS_PER_IMAGE} s")
    return frames


def _even(value: float) -> int:
    return max(2, int(value) // 2 * 2)


def video_size(first: tuple[int, int], choice: VideoSize = VideoSize.FIRST) -> tuple[int, int]:
    """Return the even video size for a first image of size ``first`` (upright).

    ``FIRST`` keeps the image's size (never enlarged); a fixed choice gives the short edge
    that many pixels. Either way the long edge is at most :data:`MAX_LONG_EDGE`.
    """
    width, height = first
    if width < 1 or height < 1:
        raise ValueError(f"no image size: {first}")
    scale = 1.0 if choice is VideoSize.FIRST else int(choice) / min(width, height)
    scale = min(scale, MAX_LONG_EDGE / max(width, height))
    return _even(width * scale), _even(height * scale)


def prepare(image: Image.Image) -> Image.Image:
    """Return ``image`` upright (EXIF orientation) as RGB, transparency on black."""
    image = ImageOps.exif_transpose(image)
    if image.mode in {"RGBA", "LA", "PA"} or "transparency" in image.info:
        rgba = image.convert("RGBA")
        black = Image.new("RGB", rgba.size)
        black.paste(rgba, mask=rgba.getchannel("A"))
        return black
    return image.convert("RGB")


def load_image(path: Path) -> Image.Image:
    """Open ``path`` as RGB, upright (an animated image gives its first frame)."""
    with Image.open(path) as image:
        return prepare(image)


def fit(image: Image.Image, size: tuple[int, int]) -> Image.Image:
    """Return ``image`` scaled to fit ``size`` as a whole, centred on black."""
    if image.size == size:
        return image
    scaled = ImageOps.contain(image, size, Image.Resampling.LANCZOS)
    canvas = Image.new("RGB", size)
    canvas.paste(scaled, ((size[0] - scaled.width) // 2, (size[1] - scaled.height) // 2))
    return canvas


def part_path(target: Path) -> Path:
    """Return the path a video is written to before it gets its name."""
    return target.with_name(f"{target.name}.part")


def encode_sequence(
    spec: SequenceSpec,
    target: Path,
    on_progress: FrameProgressFn = lambda _done, _name: None,
    check: CheckFn = lambda: None,
) -> SequenceResult:
    """Write the frames of ``spec`` as an MP4 to ``target`` (blocking; run it in a thread).

    The file is written next to ``target`` (``.part``) and renamed when complete; on an
    error or when ``check`` raises (cancelling) the partial file is removed. An image that
    cannot be read is replaced by the frame before it (black for the first one).
    """
    if not spec.frames:
        raise ValueError("a sequence needs at least one frame")
    if not MIN_FPS <= spec.fps <= MAX_FPS:
        raise ValueError(f"fps must be {MIN_FPS}..{MAX_FPS}")
    width, height = spec.size
    if width % 2 or height % 2 or width < 2 or height < 2:
        raise ValueError(f"the video size must be even: {spec.size}")
    if not video_installed():
        raise VideoError(VIDEO_MISSING)
    import av  # noqa: PLC0415 - optional extra

    part = part_path(target)
    unreadable: list[str] = []
    try:
        with av.open(
            str(part), "w", format="mp4", container_options={"movflags": "+faststart"}
        ) as out:
            stream = out.add_stream("libx264", rate=Fraction(spec.fps))
            stream.width, stream.height, stream.pix_fmt = width, height, "yuv420p"
            stream.options = {"crf": CRF, "preset": PRESET}
            time_base = Fraction(1, spec.fps)
            last_path: Path | None = None
            picture = Image.new("RGB", spec.size)
            for index, path in enumerate(spec.frames):
                check()
                if path != last_path:
                    try:
                        picture = fit(spec.loader(path), spec.size)
                    except OSError, ValueError, Image.DecompressionBombError:
                        if path.name not in unreadable:
                            unreadable.append(path.name)
                    last_path = path
                frame = av.VideoFrame.from_image(picture).reformat(format="yuv420p")
                frame.pts, frame.time_base = index, time_base
                out.mux(stream.encode(frame))
                on_progress(index + 1, path.name)
            out.mux(stream.encode(None))
        part.replace(target)
    except av.error.FFmpegError as exc:
        raise VideoError(f"{type(exc).__name__}: {exc}") from exc
    finally:
        part.unlink(missing_ok=True)
    return SequenceResult(len(spec.frames), len(spec.frames) / spec.fps, unreadable)
