"""Animated GIFs for Video2X: frames in, animated WebP out (``specs/videoskalierung.md``).

Video2X upscales videos, not GIFs. :func:`gif_to_video` writes the frames of an animated
GIF one after another into a lossless video (FFV1 in Matroska, one frame per GIF frame,
odd sizes allowed), which goes the way of every video to Video2X. :func:`encode_webp` then
turns the upscaled video into an animated WebP of the exact target size: each frame keeps
the display time it had in the GIF, the transparency comes from the GIF's frames (Video2X
knows no alpha), and the loop count is taken over. PyAV (``video`` extra) and Pillow.
"""

import struct
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

from PIL import Image, ImageSequence

from yamm.shared.video import VIDEO_MISSING, VideoError, video_installed

type ProgressFn = Callable[[float], None]
type CheckFn = Callable[[], None]

#: browsers show GIF frames shorter than this (and those without a time) for 100 ms
MIN_FRAME_MS = 20
DEFAULT_FRAME_MS = 100
#: frame rate of the intermediate video (only the order of the frames matters)
INTERMEDIATE_RATE = 25
#: quality of the lossy WebP frames (the alpha channel is stored losslessly)
WEBP_QUALITY = "90"
_MS = Fraction(1, 1000)


@dataclass(frozen=True, slots=True)
class GifTiming:
    """Display times (ms) of a GIF's frames and its loop count (WebP: ``0`` = forever)."""

    durations: tuple[int, ...]
    loop: int

    @property
    def total(self) -> int:
        """Return the length of one pass in milliseconds."""
        return sum(self.durations)


def frame_ms(raw: object) -> int:
    """Return the display time of a GIF frame as browsers show it."""
    value = raw if isinstance(raw, int | float) else 0
    return int(value) if value >= MIN_FRAME_MS else DEFAULT_FRAME_MS


def webp_loop(gif_loop: object) -> int:
    """Map a GIF's NETSCAPE loop value to a WebP loop count.

    No value: the GIF plays once. ``0``: forever. ``n``: repeated ``n`` times after the
    first pass, so ``n + 1`` passes.
    """
    if not isinstance(gif_loop, int):
        return 1
    return 0 if gif_loop == 0 else gif_loop + 1


def is_animated_gif(path: Path) -> bool:
    """Whether ``path`` is a GIF with more than one frame (blocking; ``False`` if unreadable)."""
    if path.suffix.lower() != ".gif":
        return False
    try:
        with Image.open(path) as image:
            return image.format == "GIF" and getattr(image, "n_frames", 1) > 1
    except OSError:
        return False


def _frames(image: Image.Image) -> Iterator[Image.Image]:
    """Yield the GIF's frames as whole RGBA pictures (disposal applied by Pillow)."""
    for frame in ImageSequence.Iterator(image):
        yield frame.convert("RGBA")


def gif_timing(path: Path) -> GifTiming:
    """Read the display time of every frame and the loop count of a GIF (blocking)."""
    try:
        with Image.open(path) as image:
            durations = tuple(
                frame_ms(frame.info.get("duration")) for frame in ImageSequence.Iterator(image)
            )
            loop = webp_loop(image.info.get("loop"))
    except OSError as exc:
        raise VideoError(f"GIF nicht lesbar: {exc}") from exc
    if not durations:
        raise VideoError(f"GIF ohne Frames: {path.name}")
    return GifTiming(durations, loop)


def gif_to_video(source: Path, target: Path, check: CheckFn = lambda: None) -> GifTiming:
    """Write the frames of the GIF ``source`` as a lossless video to ``target`` (blocking).

    One video frame per GIF frame at a constant rate; transparent pixels keep the colour
    the GIF gives them. Returns the GIF's timing.
    """
    if not video_installed():
        raise VideoError(VIDEO_MISSING)
    import av  # noqa: PLC0415 - optional extra
    import av.error  # noqa: PLC0415

    timing = gif_timing(source)
    try:
        with Image.open(source) as image, av.open(str(target), "w", format="matroska") as out:
            stream = out.add_stream("ffv1", rate=INTERMEDIATE_RATE)
            stream.cctx.width, stream.cctx.height = image.size
            stream.cctx.pix_fmt = "bgr0"
            for number, frame in enumerate(_frames(image)):
                check()
                video_frame = av.VideoFrame.from_image(frame.convert("RGB"))
                video_frame.pts = number
                out.mux(stream.encode(video_frame.reformat(format="bgr0")))
            out.mux(stream.encode())
    except av.error.FFmpegError as exc:
        raise VideoError(f"{type(exc).__name__}: {exc}") from exc
    except OSError as exc:
        if isinstance(exc, VideoError):
            raise
        raise VideoError(f"GIF nicht lesbar: {exc}") from exc
    return timing


def frame_times(timing: GifTiming, count: int) -> list[tuple[int, int]]:
    """Return start and length (ms) of ``count`` upscaled frames.

    Normally ``count`` is the GIF's frame count and each frame keeps its own time. Should
    Video2X return a different number, the pass is spread evenly over them.
    """
    if count <= 0:
        return []
    if count == len(timing.durations):
        lengths = list(timing.durations)
    else:
        step = timing.total / count
        ends = [round(step * (n + 1)) for n in range(count)]
        lengths = [end - start for start, end in zip([0, *ends[:-1]], ends, strict=True)]
    starts = [sum(lengths[:n]) for n in range(count)]
    return list(zip(starts, lengths, strict=True))


def encode_webp(
    upscaled: Path,
    gif: Path,
    target: Path,
    size: tuple[int, int],
    on_progress: ProgressFn = lambda _fraction: None,
    check: CheckFn = lambda: None,
) -> None:
    """Write the upscaled frames of ``gif`` as an animated WebP of ``size`` (blocking).

    ``upscaled`` is Video2X's result of :func:`gif_to_video`. Frames are scaled to
    ``size`` (Lanczos), get the GIF frame's transparency scaled alike, and keep its time.
    ``target`` is written whatever its suffix, as WebP.
    """
    if not video_installed():
        raise VideoError(VIDEO_MISSING)
    import av  # noqa: PLC0415 - optional extra
    import av.error  # noqa: PLC0415
    import numpy as np  # noqa: PLC0415 - comes with the video extra

    timing = gif_timing(gif)
    try:
        with av.open(str(upscaled)) as src:
            stream = next(iter(src.streams.video), None)
            if stream is None:
                raise VideoError(f"no video stream: {upscaled.name}")
            count = stream.frames or sum(1 for _ in src.decode(stream))
        times = frame_times(timing, count)
        with (
            av.open(str(upscaled)) as src,
            Image.open(gif) as image,
            av.open(str(target), "w", format="webp", options={"loop": str(timing.loop)}) as out,
        ):
            gif_count = len(timing.durations)
            webp = out.add_stream("libwebp_anim", rate=1000)
            webp.cctx.width, webp.cctx.height = size
            webp.cctx.pix_fmt = "bgra"
            webp.codec_context.time_base = _MS
            webp.cctx.options = {"quality": WEBP_QUALITY}
            originals = _frames(image)
            original, original_index = next(originals), 0
            written = 0
            for number, frame in enumerate(src.decode(src.streams.video[0])):
                check()
                if number >= len(times):
                    break
                wanted = number * gif_count // len(times)
                while original_index < wanted:
                    original, original_index = next(originals), original_index + 1
                picture = frame.to_image().convert("RGB")
                if picture.size != size:
                    picture = picture.resize(size, Image.Resampling.LANCZOS)
                alpha = original.getchannel("A")
                if alpha.getextrema() != (255, 255):
                    picture.putalpha(alpha.resize(size, Image.Resampling.LANCZOS))
                else:
                    picture.putalpha(255)
                start, length = times[number]
                out_frame = av.VideoFrame.from_ndarray(np.asarray(picture), format="rgba")
                out_frame = out_frame.reformat(format="bgra")
                out_frame.pts, out_frame.time_base, out_frame.duration = start, _MS, length
                out.mux(webp.encode(out_frame))
                written += 1
                on_progress(written / len(times))
            out.mux(webp.encode())
    except av.error.FFmpegError as exc:
        raise VideoError(f"{type(exc).__name__}: {exc}") from exc
    except (OSError, StopIteration) as exc:
        if isinstance(exc, VideoError):
            raise
        raise VideoError(f"WebP nicht geschrieben: {exc}") from exc
    if not written:
        raise VideoError(f"no frame to encode: {upscaled.name}")
    start, length = times[written - 1]
    fix_last_duration(target, start + length)


def fix_last_duration(path: Path, total: int) -> None:
    """Let the last frame of an animated WebP last until ``total`` ms (blocking).

    FFmpeg's encoder guesses the last frame's time. Frame times live in the ``ANMF``
    chunks (24 bits at offset 12 of the payload); libwebp may have merged equal frames,
    so the last chunk gets what the others leave of ``total``.
    """
    data = bytearray(path.read_bytes())
    if bytes(data[:4]) != b"RIFF" or bytes(data[8:12]) != b"WEBP":
        raise VideoError(f"no WebP file: {path.name}")
    offset, chunks = 12, list[int]()
    while offset + 8 <= len(data):
        tag = bytes(data[offset : offset + 4])
        (length,) = struct.unpack_from("<I", data, offset + 4)
        if tag == b"ANMF":
            chunks.append(offset + 8)
        offset += 8 + length + (length & 1)
    if not chunks:
        return  # a single picture (all frames alike): nothing to time
    *before, last = chunks
    shown = sum(int.from_bytes(data[c + 12 : c + 15], "little") for c in before)
    duration = max(1, min(total - shown, 0xFFFFFF))
    data[last + 12 : last + 15] = duration.to_bytes(3, "little")
    path.write_bytes(bytes(data))
