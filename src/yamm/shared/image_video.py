"""Videos from images as browser-playable MP4 files (``specs/bildvideo.md``).

An image sequence shows every image for one frame, a slideshow holds it for seconds
(H.264, ``yuv420p``, no sound). The frames are encoded one after the other, so a sequence
of thousands of images needs no more memory than one or two images.
PyAV comes with the optional extra ``video``; the pure helpers work without it.
"""

import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from fractions import Fraction
from pathlib import Path
from typing import Final

from PIL import Image, ImageEnhance, ImageFilter, ImageOps

from yamm.shared.video import CRF, PRESET, VIDEO_MISSING, VideoError, video_installed

#: longest edge of a video; larger videos are scaled down (browsers and H.264 levels)
MAX_LONG_EDGE: Final = 3840
#: frame rates a sequence may have
MIN_FPS: Final = 1
MAX_FPS: Final = 60
#: how often a sequence may run in one video
MAX_REPEAT: Final = 20
#: frame rate of a video with cuts whose images stand for whole or half seconds
#: ("Sekunden pro Bild"): an image is held for several equal frames
HOLD_FPS: Final = 2
#: its frame rate when the time of an image is given in tenths of a second
TENTHS_FPS: Final = 10
#: frame rate of a video whose images cross-fade into each other: every frame stands for
#: two refreshes of a 60 Hz screen (24 fps alternates two and three, a fade judders), and
#: every half second is a whole number of frames
FADE_FPS: Final = 30
#: frame rates of a slideshow (:data:`FADE_FPS`, or 25 for TVs and players running at 50 Hz)
SLIDESHOW_FPS: Final = (25, 30)
#: a slideshow of a fixed size has the shape of a screen, whatever its first image is
SCREEN_ASPECT: Final = Fraction(16, 9)
#: shortest and longest time one image may stand, in seconds
MIN_SECONDS_PER_IMAGE: Final = 0.1
MAX_SECONDS_PER_IMAGE: Final = 60
#: shortest and longest cross-fade, in seconds (a slideshow's takes a little longer)
MIN_FADE_SECONDS: Final = 0.1
MIN_SLIDESHOW_FADE_SECONDS: Final = 0.2
MAX_FADE_SECONDS: Final = 2.0
#: most frames an image may be held for (the longest time at the fastest rate)
MAX_HOLD: Final = MAX_SECONDS_PER_IMAGE * FADE_FPS
#: most images ordered by similarity (the distance matrix grows with their square)
MAX_FLOW_IMAGES: Final = 3000
#: time the improvement of an order by similarity may take, in seconds
FLOW_SECONDS: Final = 3.0

#: width the blurred background is computed at (blurring the full size would take seconds)
_BLUR_WIDTH: Final = 320
#: radius of the blur at that width and how bright the background stays
_BLUR_RADIUS: Final = 10
_BLUR_BRIGHTNESS: Final = 0.55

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


class FitMode(StrEnum):
    """How an image of another shape goes into the video's frame."""

    CONTAIN = "contain"  # the whole image on black
    COVER = "cover"  # filling the frame, the overhang cut off on both sides
    BLUR = "blur"  # the whole image on a blurred, darkened copy of itself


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
    #: frames at the end of every image that cross-fade into the next one (0: cuts)
    fade: int = 0
    fit: FitMode = FitMode.CONTAIN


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
    if not 1 <= hold <= MAX_HOLD:
        raise ValueError(f"hold must be 1..{MAX_HOLD}")
    run = list(range(count))
    if pingpong:
        run += list(range(count - 2, 0, -1))
    return [index for index in run for _ in range(hold)] * repeat


def cut_fps(seconds_per_image: float) -> int:
    """Return the lowest frame rate that shows an image exactly ``seconds_per_image`` long."""
    return HOLD_FPS if (seconds_per_image * HOLD_FPS).is_integer() else TENTHS_FPS


def hold_frames(seconds_per_image: float, fps: int = HOLD_FPS) -> int:
    """Return the frames at ``fps`` that show an image ``seconds_per_image`` long."""
    frames = round(seconds_per_image * fps)
    if not 1 <= frames <= MAX_SECONDS_PER_IMAGE * fps:
        raise ValueError(f"an image stands 1/{fps}..{MAX_SECONDS_PER_IMAGE} s")
    return frames


def ease(share: float) -> float:
    """How far a cross-fade has got at ``share`` of its time (smoothstep).

    The fade starts and ends gently instead of changing at full speed at once.
    """
    return share * share * (3 - 2 * share)


def fade_frames(fade_seconds: float, hold: int, fps: int = FADE_FPS) -> int:
    """Return the frames of a cross-fade of ``fade_seconds`` at ``fps``.

    A fade takes its frames from the end of an image that stands ``hold`` frames; it may
    take at most half of them, so every image is seen on its own.
    """
    if not MIN_FADE_SECONDS <= fade_seconds <= MAX_FADE_SECONDS:
        raise ValueError(f"a fade takes {MIN_FADE_SECONDS}..{MAX_FADE_SECONDS} s")
    if fade_seconds * fps > hold / 2 + 1e-6:
        raise ValueError("a fade takes at most half the time of an image")
    # half of an odd number of frames: rounding must not go beyond the half
    return max(1, min(round(fade_seconds * fps), hold // 2))


def flow_order(vectors: Sequence[Sequence[float]], *, budget: float = FLOW_SECONDS) -> list[int]:
    """Return an order of the images of ``vectors`` in which neighbours look alike.

    The path starts at the first image; it is built by always going to the nearest image
    left (cosine distance) and then improved by reversing stretches of it (2-opt) for at
    most ``budget`` seconds. Needs numpy (extra ``video``).
    """
    import numpy as np  # noqa: PLC0415 - optional extra

    count = len(vectors)
    if count < 3:
        return list(range(count))
    matrix = np.asarray(vectors, dtype=np.float32)
    matrix /= np.maximum(np.linalg.norm(matrix, axis=1, keepdims=True), 1e-12)
    distance = 1.0 - matrix @ matrix.T
    order = [0]
    left = np.ones(count, dtype=bool)
    left[0] = False
    for _ in range(count - 1):
        row = np.where(left, distance[order[-1]], np.inf)
        nearest = int(np.argmin(row))
        order.append(nearest)
        left[nearest] = False
    path = np.array(order)
    deadline = time.monotonic() + budget
    improved = True
    while improved and time.monotonic() < deadline:
        improved = False
        for i in range(1, count - 1):
            # reverse path[i..j]: the edges (i-1, i) and (j, j+1) become (i-1, j) and (i, j+1)
            before, first = path[i - 1], path[i]
            ends = path[i + 1 :]
            nexts = np.append(path[i + 2 :], -1)
            gain = distance[before, first] - distance[before, ends]
            inner = nexts >= 0
            gain[inner] += distance[ends[inner], nexts[inner]] - distance[first, nexts[inner]]
            j = int(np.argmax(gain))
            if gain[j] > 1e-6:
                path[i : i + j + 2] = path[i : i + j + 2][::-1].copy()
                improved = True
            if time.monotonic() >= deadline:
                break
    return [int(i) for i in path]


def _even(value: float | Fraction) -> int:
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


def screen_size(choice: VideoSize) -> tuple[int, int]:
    """Return the size of a 16:9 video whose short edge is the fixed ``choice``."""
    if choice is VideoSize.FIRST:
        raise ValueError("a screen size needs a fixed short edge")
    height = int(choice)
    return _even(height * SCREEN_ASPECT), _even(height)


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


def _blurred(image: Image.Image, size: tuple[int, int]) -> Image.Image:
    """Return ``image`` filling ``size``, blurred and darkened (a background)."""
    width = min(_BLUR_WIDTH, size[0])
    small = ImageOps.fit(
        image, (width, max(1, round(width * size[1] / size[0]))), Image.Resampling.BILINEAR
    )
    small = small.filter(ImageFilter.GaussianBlur(_BLUR_RADIUS))
    return (
        ImageEnhance.Brightness(small)
        .enhance(_BLUR_BRIGHTNESS)
        .resize(size, Image.Resampling.BICUBIC)
    )


def fit(image: Image.Image, size: tuple[int, int], mode: FitMode = FitMode.CONTAIN) -> Image.Image:
    """Return ``image`` as a frame of ``size``: whole on black, filling or whole on a blur."""
    if image.size == size:
        return image
    if mode is FitMode.COVER:
        return ImageOps.fit(image, size, Image.Resampling.LANCZOS)
    scaled = ImageOps.contain(image, size, Image.Resampling.LANCZOS)
    if scaled.size == size:
        return scaled
    canvas = _blurred(image, size) if mode is FitMode.BLUR else Image.new("RGB", size)
    canvas.paste(scaled, ((size[0] - scaled.width) // 2, (size[1] - scaled.height) // 2))
    return canvas


def part_path(target: Path) -> Path:
    """Return the path a video is written to before it gets its name."""
    return target.with_name(f"{target.name}.part")


def _runs(frames: Sequence[Path]) -> list[tuple[Path, int]]:
    """Group equal neighbouring frames: ``[a, a, b]`` -> ``[(a, 2), (b, 1)]``."""
    runs: list[tuple[Path, int]] = []
    for path in frames:
        if runs and runs[-1][0] == path:
            runs[-1] = (path, runs[-1][1] + 1)
        else:
            runs.append((path, 1))
    return runs


def encode_sequence(
    spec: SequenceSpec,
    target: Path,
    on_progress: FrameProgressFn = lambda _done, _name: None,
    check: CheckFn = lambda: None,
) -> SequenceResult:
    """Write the frames of ``spec`` as an MP4 to ``target`` (blocking; run it in a thread).

    The file is written next to ``target`` (``.part``) and renamed when complete; on an
    error or when ``check`` raises (cancelling) the partial file is removed. An image that
    cannot be read is replaced by the frame before it (black for the first one). With
    ``spec.fade`` the last frames of every image blend into the next one.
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
    import av.error  # noqa: PLC0415 - optional extra

    part = part_path(target)
    unreadable: list[str] = []

    def load(path: Path, before: Image.Image) -> Image.Image:
        try:
            return fit(spec.loader(path), spec.size, spec.fit)
        except OSError, ValueError, Image.DecompressionBombError:
            if path.name not in unreadable:
                unreadable.append(path.name)
            return before

    try:
        with av.open(
            str(part), "w", format="mp4", container_options={"movflags": "+faststart"}
        ) as out:
            stream = out.add_stream("libx264", rate=Fraction(spec.fps))
            codec = stream.cctx
            codec.width, codec.height, codec.pix_fmt = width, height, "yuv420p"
            codec.options = {"crf": CRF, "preset": PRESET}
            if spec.fade:
                # B-frames interpolate a fade in stairs (pairs of equal steps, then a jump)
                codec.options["x264-params"] = "bframes=0"
            time_base = Fraction(1, spec.fps)
            written = 0

            def emit(frame: av.VideoFrame, name: str) -> None:
                nonlocal written
                check()
                frame.pts, frame.time_base = written, time_base
                out.mux(stream.encode(frame))
                written += 1
                on_progress(written, name)

            runs = _runs(spec.frames)
            picture = load(runs[0][0], Image.new("RGB", spec.size))
            for number, (path, length) in enumerate(runs):
                following = runs[number + 1][0] if number + 1 < len(runs) else None
                fade = min(spec.fade, length - 1) if following is not None else 0
                # an image held for many frames is converted once and sent again
                still = av.VideoFrame.from_image(picture).reformat(format="yuv420p")
                for _ in range(length - fade):
                    emit(still, path.name)
                if following is None:
                    break
                upcoming = load(following, picture)
                for step in range(1, fade + 1):
                    mixed = Image.blend(picture, upcoming, ease(step / (fade + 1)))
                    emit(av.VideoFrame.from_image(mixed).reformat(format="yuv420p"), path.name)
                picture = upcoming
            out.mux(stream.encode(None))
        part.replace(target)
    except av.error.FFmpegError as exc:
        raise VideoError(f"{type(exc).__name__}: {exc}") from exc
    finally:
        part.unlink(missing_ok=True)
    return SequenceResult(len(spec.frames), len(spec.frames) / spec.fps, unreadable)
