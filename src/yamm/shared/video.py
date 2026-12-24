"""Video files: metadata and poster frames (PyAV, optional extra ``video``)."""

import importlib.util
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from fractions import Fraction
from pathlib import Path
from typing import TYPE_CHECKING

from PIL import Image

if TYPE_CHECKING:
    import av
    import av.container
    import av.error
    import av.stream
    from av.audio.stream import AudioStream
    from av.video.stream import VideoStream

VIDEO_MISSING = "video dependencies missing, run: uv sync --extra video"

# The poster frame lies this far into the video; the first frame is often black.
POSTER_POSITION = 0.1


class VideoError(OSError):
    """A video file that cannot be read (or PyAV is not installed)."""


class PlaybackPlan(StrEnum):
    """What a browser needs for a video file."""

    NATIVE = "native"  # plays as it is
    REMUX = "remux"  # codecs fit, only the container is wrong: repack, no re-encoding
    TRANSCODE = "transcode"  # codecs a browser cannot play: encode H.264 + AAC


@dataclass(frozen=True, slots=True)
class VideoMeta:
    """Container metadata of a video file."""

    width: int | None
    height: int | None
    duration: float | None
    created_at: datetime | None
    #: what a browser needs to play the file (``None``: not decided)
    playback: PlaybackPlan | None = None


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
    import av.error  # noqa: PLC0415 - optional extra

    try:
        with av.open(str(path)) as container:
            stream = _first_video(container)
            if stream is None:
                raise VideoError(f"no video stream: {path.name}")
            seconds = container.duration / av.time_base if container.duration else None
            return VideoMeta(
                stream.codec_context.width or None,
                stream.codec_context.height or None,
                seconds,
                _creation_time(container.metadata.get("creation_time")),
                _plan_of(path, container, stream),
            )
    except av.error.FFmpegError as exc:
        raise VideoError(f"{type(exc).__name__}: {exc}") from exc


def poster_frame(path: Path) -> Image.Image:
    """Return a frame about a tenth into the video (blocking).

    Seeking is only a shortcut: some files (e.g. WebM clips with a single keyframe whose
    index points at delta frames) land where nothing can be decoded. Then the video is
    decoded from its start up to the poster position, as a browser plays it.
    """
    if not video_installed():
        raise VideoError(VIDEO_MISSING)
    import av.error  # noqa: PLC0415 - optional extra

    try:
        with av.open(str(path)) as container:
            stream = _first_video(container)
            if stream is None:
                raise VideoError(f"no video stream: {path.name}")
            target = 0.0
            if container.duration:
                target = container.duration / av.time_base * POSTER_POSITION
            if target:
                try:
                    container.seek(int(target * av.time_base))
                    if (
                        poster := _decode_up_to(container, stream, target, seeked=True)
                    ) is not None:
                        return poster.to_image()
                except av.error.FFmpegError:
                    pass
        with av.open(str(path)) as container:
            stream = _first_video(container)
            assert stream is not None  # found by the first attempt
            if (poster := _decode_up_to(container, stream, target, seeked=False)) is not None:
                return poster.to_image()
    except av.error.FFmpegError as exc:
        raise VideoError(f"{type(exc).__name__}: {exc}") from exc
    raise VideoError(f"no frame to decode: {path.name}")


def _seconds(frame: av.VideoFrame) -> float | None:
    """Return the frame's time in seconds (``None`` without a timestamp; the stubs omit it)."""
    return frame.time


def _decode_up_to(
    container: av.container.InputContainer,
    stream: VideoStream,
    target: float,
    *,
    seeked: bool,
) -> av.VideoFrame | None:
    """Decode up to the first frame at ``target`` seconds (or the last one before it).

    After a seek decoding starts at the next keyframe (``None`` if there is none) and a
    broken packet fails; from the start broken packets are skipped like a player does,
    the call fails only if not a single frame could be decoded.
    """
    import av.error  # noqa: PLC0415 - optional extra

    poster = None
    failure: av.error.InvalidDataError | None = None
    started = not seeked
    for packet in container.demux(stream):
        if not started:
            if not packet.is_keyframe:
                continue
            started = True
        try:
            frames = stream.decode(packet)
        except av.error.InvalidDataError as exc:
            if seeked:
                raise
            failure = failure or exc
            continue
        for frame in frames:
            poster = frame
            if (seconds := _seconds(frame)) is None or seconds >= target:
                return poster
    if poster is None and failure is not None:
        raise failure
    return poster


#: containers browsers open (the codecs inside still decide)
_NATIVE_SUFFIXES = {".mp4": "mp4", ".m4v": "mp4", ".mov": "mp4", ".webm": "webm"}
#: codecs allowed in an MP4 that every current browser plays
_MP4_VIDEO = {"h264", "vp9", "av1"}
_MP4_AUDIO = {"aac", "mp3", "opus"}
_WEBM_VIDEO = {"vp8", "vp9", "av1"}
_WEBM_AUDIO = {"vorbis", "opus"}

#: H.264 encoder settings of every video YAMM writes (``veryfast``: speed over file size)
CRF = "23"
PRESET = "veryfast"
#: quality of upscaled videos (the AI result deserves more than :data:`CRF`)
UPSCALED_CRF = "18"
_AUDIO_RATE = 48000

type ProgressFn = Callable[[float], None]
type CheckFn = Callable[[], None]


def playback_plan(path: Path) -> PlaybackPlan:
    """Decide how ``path`` gets playable in a browser (blocking)."""
    if not video_installed():
        raise VideoError(VIDEO_MISSING)
    import av.error  # noqa: PLC0415 - optional extra

    try:
        with av.open(str(path)) as container:
            video = _first_video(container)
            if video is None:
                raise VideoError(f"no video stream: {path.name}")
            return _plan_of(path, container, video)
    except av.error.FFmpegError as exc:
        raise VideoError(f"{type(exc).__name__}: {exc}") from exc


def _plan_of(
    path: Path, container: av.container.InputContainer, video: VideoStream
) -> PlaybackPlan:
    """Decide from the open ``container`` and its ``video`` stream what a browser needs."""
    vcodec = video.codec_context.name
    acodecs = {s.codec_context.name for s in container.streams.audio}
    # 10 bit or 4:4:4 H.264 is not played by browsers
    plain = video.codec_context.pix_fmt in {"yuv420p", "yuvj420p", None, ""}
    kind = _NATIVE_SUFFIXES.get(path.suffix.lower())
    if kind == "webm" and vcodec in _WEBM_VIDEO and acodecs <= _WEBM_AUDIO:
        return PlaybackPlan.NATIVE
    if plain and vcodec in _MP4_VIDEO and acodecs <= _MP4_AUDIO:
        return PlaybackPlan.NATIVE if kind == "mp4" else PlaybackPlan.REMUX
    return PlaybackPlan.TRANSCODE


def convert_for_playback(
    source: Path,
    target: Path,
    plan: PlaybackPlan,
    on_progress: ProgressFn = lambda _fraction: None,
    check: CheckFn = lambda: None,
) -> None:
    """Write an MP4 browsers play to ``target`` (blocking; call it in a worker thread).

    ``plan`` ``REMUX`` repacks the streams, ``TRANSCODE`` encodes H.264 and AAC.
    ``on_progress`` gets the converted share (0..1); ``check`` may raise to stop.
    """
    if plan is PlaybackPlan.NATIVE:
        raise ValueError("a native video needs no conversion")
    if not video_installed():
        raise VideoError(VIDEO_MISSING)
    import av.error  # noqa: PLC0415 - optional extra

    def run(mode: PlaybackPlan) -> None:
        with av.open(str(source)) as src, av.open(str(target), "w", format="mp4") as out:
            (_remux if mode is PlaybackPlan.REMUX else _transcode)(src, out, on_progress, check)

    try:
        try:
            run(plan)
        except VideoError, av.error.FFmpegError:
            if plan is not PlaybackPlan.REMUX:
                raise
            run(PlaybackPlan.TRANSCODE)  # repacking was not possible: encode instead
    except av.error.FFmpegError as exc:
        raise VideoError(f"{type(exc).__name__}: {exc}") from exc


def encode_scaled(
    source: Path,
    target: Path,
    size: tuple[int, int],
    on_progress: ProgressFn = lambda _fraction: None,
    check: CheckFn = lambda: None,
) -> None:
    """Write ``source`` as a browser-playable MP4 of ``size`` to ``target`` (blocking).

    H.264 (CRF :data:`UPSCALED_CRF`, Lanczos where the size changes) and AAC; used for
    upscaled videos, whose intermediate file is nearly lossless. ``target`` is written
    whatever its suffix, as MP4.
    """
    if not video_installed():
        raise VideoError(VIDEO_MISSING)
    import av.error  # noqa: PLC0415 - optional extra

    try:
        with av.open(str(source)) as src, av.open(str(target), "w", format="mp4") as out:
            if _first_video(src) is None:
                raise VideoError(f"no video stream: {source.name}")
            _transcode(src, out, on_progress, check, size, UPSCALED_CRF)
    except av.error.FFmpegError as exc:
        raise VideoError(f"{type(exc).__name__}: {exc}") from exc


def _first_video(container: av.container.InputContainer) -> VideoStream | None:
    return next(iter(container.streams.video), None)


def _first_audio(container: av.container.InputContainer) -> AudioStream | None:
    return next(iter(container.streams.audio), None)


def _share(container: av.container.InputContainer, seconds: float | None) -> float:
    total = container.duration / 1_000_000 if container.duration else 0.0
    return min(1.0, seconds / total) if total and seconds is not None else 0.0


def _remux(
    src: av.container.InputContainer,
    out: av.container.OutputContainer,
    on_progress: ProgressFn,
    check: CheckFn,
) -> None:
    video, audio = _first_video(src), _first_audio(src)
    assert video is not None
    mapping: dict[int, av.stream.Stream] = {video.index: out.add_stream_from_template(video)}
    if audio is not None:
        mapping[audio.index] = out.add_stream_from_template(audio)
    # Matroska packets come without decode times until the demuxer knows the reorder depth:
    # hold them back and count backwards from the first known time
    pending: dict[int, list[av.Packet[av.stream.Stream]]] = {index: [] for index in mapping}
    sources = {s.index: s for s in (video, audio) if s is not None}
    for packet in src.demux(*[s for s in (video, audio) if s is not None]):
        check()
        if packet.size == 0:  # the flush packet at the end
            continue
        index = packet.stream_index
        if packet.dts is None:
            pending[index].append(packet)
            continue
        step = max(1, packet.duration or _frame_step(sources[index]))
        held_packets = pending[index]
        for number, held in enumerate(held_packets):
            held.dts = packet.dts - (len(held_packets) - number) * step
            _mux_remuxed(held, mapping, out, src, on_progress, video.index)
        pending[index].clear()
        _mux_remuxed(packet, mapping, out, src, on_progress, video.index)
    if any(pending.values()):
        raise VideoError("packets without decode times")


def _frame_step(stream: av.stream.Stream) -> int:
    """Return the length of a video frame (or 1) in the stream's time base units."""
    rate = getattr(stream, "average_rate", None)
    return round(1 / (rate * stream.time_base)) if rate and stream.time_base else 1


def _mux_remuxed(
    packet: av.Packet[av.stream.Stream],
    mapping: dict[int, av.stream.Stream],
    out: av.container.OutputContainer,
    src: av.container.InputContainer,
    on_progress: ProgressFn,
    video_index: int,
) -> None:
    seconds = float(packet.dts * packet.time_base) if packet.dts is not None else None
    index = packet.stream_index
    packet.stream = mapping[index]
    out.mux(packet)
    if index == video_index:
        on_progress(_share(src, seconds))


def _transcode(
    src: av.container.InputContainer,
    out: av.container.OutputContainer,
    on_progress: ProgressFn,
    check: CheckFn,
    size: tuple[int, int] | None = None,
    crf: str = CRF,
) -> None:
    """Encode the first video and audio stream as H.264/AAC, at ``size`` if given."""
    import av  # noqa: PLC0415 - optional extra

    video, audio = _first_video(src), _first_audio(src)
    assert video is not None
    rate = video.average_rate or Fraction(25)
    vout = out.add_stream("libx264", rate=rate)
    vout.cctx.width, vout.cctx.height = size or (
        video.codec_context.width // 2 * 2,
        video.codec_context.height // 2 * 2,
    )
    vout.cctx.pix_fmt = "yuv420p"
    vout.cctx.options = {"crf": crf, "preset": PRESET}
    aout = resampler = None
    if audio is not None:
        aout = out.add_stream("aac", rate=_AUDIO_RATE)
        aout.cctx.layout = "stereo"
        resampler = av.AudioResampler(format="fltp", layout="stereo", rate=_AUDIO_RATE)
    last_pts = -1
    for packet in src.demux(*[s for s in (video, audio) if s is not None]):
        check()
        # the stream, not ``stream_index``: PyAV 19.1 numbers every flush packet 0
        if packet.stream is video:
            for frame in video.decode(packet):
                last_pts = max(last_pts + 1, round(float(frame.time or 0) * float(rate)))
                scaled = frame.reformat(
                    width=vout.cctx.width,
                    height=vout.cctx.height,
                    format="yuv420p",
                    interpolation="LANCZOS" if size else None,
                )
                scaled.pts, scaled.time_base = last_pts, 1 / rate
                out.mux(vout.encode(scaled))
                on_progress(_share(src, frame.time))
        elif (
            audio is not None
            and packet.stream is audio
            and resampler is not None
            and aout is not None
        ):
            for frame in audio.decode(packet):
                frame.pts = None  # the resampler numbers the output itself
                for resampled in resampler.resample(frame):
                    out.mux(aout.encode(resampled))
    out.mux(vout.encode(None))
    if aout is not None and resampler is not None:
        for resampled in resampler.resample(None):
            out.mux(aout.encode(resampled))
        out.mux(aout.encode(None))
