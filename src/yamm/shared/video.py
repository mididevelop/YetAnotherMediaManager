"""Video files: metadata and poster frames (PyAV, optional extra ``video``)."""

import importlib.util
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from fractions import Fraction
from pathlib import Path
from typing import TYPE_CHECKING

from PIL import Image

from yamm.shared.geo import GeoPoint, from_iso6709

if TYPE_CHECKING:
    import av
    import av.container
    import av.error
    import av.stream
    from av.audio.stream import AudioStream
    from av.video.stream import VideoStream

VIDEO_MISSING = "video dependencies missing, run: uv sync --extra video"

#: where a poster frame is looked for (share of the length), in order: the first is
#: taken unless it is dim (the first frame is often black, many clips open on a title)
POSTER_POSITIONS = (0.1, 0.2, 0.3, 0.4, 0.5, 0.6)
#: a frame with at least this share of near-black pixels is dim
DIM_SHARE = 0.9
#: luma below which a pixel counts as near-black
_BLACK = 24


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
    #: where it was recorded (phones write ISO 6709 into MP4/QuickTime; ``None``: unknown)
    location: GeoPoint | None = None


def video_installed() -> bool:
    """Whether PyAV is importable (the ``video`` extra)."""
    return importlib.util.find_spec("av") is not None


#: container tags that hold the recording position (ISO 6709)
_LOCATION_TAGS = ("location", "com.apple.quicktime.location.ISO6709", "location-eng")


def _location(metadata: Mapping[str, str]) -> GeoPoint | None:
    """Return the recording position of the container's tags (``None``: none or unreadable)."""
    for key in _LOCATION_TAGS:
        if point := from_iso6709(metadata.get(key)):
            return point
    return None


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
                _location(container.metadata),
            )
    except av.error.FFmpegError as exc:
        raise VideoError(f"{type(exc).__name__}: {exc}") from exc


def poster_frame(path: Path, at: float | None = None) -> Image.Image:
    """Return the poster frame of a video (blocking).

    ``at`` (seconds) is a frame chosen by hand. Otherwise the frame a tenth into the
    video, unless it is dim (intros, fades and title cards on black): then later
    positions (:data:`POSTER_POSITIONS`) are looked at too, and the first frame that is
    not dim, or else the least dim one, is taken.

    Seeking is only a shortcut: some files (e.g. WebM clips with a single keyframe whose
    index points at delta frames) land where nothing can be decoded. Then the video is
    decoded from its start through the positions, as a browser plays it.
    """
    if not video_installed():
        raise VideoError(VIDEO_MISSING)
    import av.error  # noqa: PLC0415 - optional extra

    try:
        with av.open(str(path)) as container:
            stream = _first_video(container)
            if stream is None:
                raise VideoError(f"no video stream: {path.name}")
            targets = _poster_targets(container, at)
            if (
                targets[0]
                and (poster := _brightest(_seeked(container, stream, targets))) is not None
            ):
                return poster
        with av.open(str(path)) as container:
            stream = _first_video(container)
            assert stream is not None  # found by the first attempt
            if (poster := _brightest(_from_start(container, stream, targets))) is not None:
                return poster
    except av.error.FFmpegError as exc:
        raise VideoError(f"{type(exc).__name__}: {exc}") from exc
    raise VideoError(f"no frame to decode: {path.name}")


def _poster_targets(container: av.container.InputContainer, at: float | None) -> list[float]:
    """Return the seconds to look at for a poster frame, in order."""
    import av  # noqa: PLC0415 - optional extra

    if at is not None:
        return [max(at, 0.0)]
    if not container.duration:
        return [0.0]
    seconds = container.duration / av.time_base
    return [seconds * position for position in POSTER_POSITIONS]


def dark_share(image: Image.Image) -> float:
    """Return the share of near-black pixels of ``image`` (0 to 1)."""
    small = image.convert("L")
    small.thumbnail((64, 64))
    histogram = small.histogram()
    return sum(histogram[:_BLACK]) / max(sum(histogram), 1)


def _brightest(pictures: Iterable[Image.Image]) -> Image.Image | None:
    """Return the first picture that is not dim, else the least dim (``None``: none)."""
    best, best_share = None, 2.0
    for picture in pictures:
        share = dark_share(picture)
        if share < best_share:
            best, best_share = picture, share
        if share < DIM_SHARE:
            break
    return best


def _seeked(
    container: av.container.InputContainer, stream: VideoStream, targets: Sequence[float]
) -> Iterator[Image.Image]:
    """Seek to each target and yield its frame; stop where a seek finds nothing."""
    import av  # noqa: PLC0415 - optional extra
    import av.error  # noqa: PLC0415 - optional extra

    for target in targets:
        try:
            container.seek(int(target * av.time_base))
            frame = _frame_at(_frames(container, stream, seeked=True), target)
        except av.error.FFmpegError:
            return
        if frame is None:
            return
        yield frame.to_image()


def _from_start(
    container: av.container.InputContainer, stream: VideoStream, targets: Sequence[float]
) -> Iterator[Image.Image]:
    """Decode from the start and yield the frame at each target (the last at the end)."""
    frames = _frames(container, stream, seeked=False)
    for target in targets:
        frame = _frame_at(frames, target)
        if frame is None:
            return
        yield frame.to_image()


def _seconds(frame: av.VideoFrame) -> float | None:
    """Return the frame's time in seconds (``None`` without a timestamp; the stubs omit it)."""
    return frame.time


def _frame_at(frames: Iterator[av.VideoFrame], target: float) -> av.VideoFrame | None:
    """Take frames up to the first at ``target`` seconds (or the last one before it)."""
    last = None
    for frame in frames:
        last = frame
        if (seconds := _seconds(frame)) is None or seconds >= target:
            return frame
    return last


def _frames(
    container: av.container.InputContainer,
    stream: VideoStream,
    *,
    seeked: bool,
) -> Iterator[av.VideoFrame]:
    """Decode the frames of ``stream`` from where the container stands.

    After a seek decoding starts at the next keyframe and a broken packet fails; from
    the start broken packets are skipped like a player does, and the failure is only
    raised if not a single frame could be decoded.
    """
    import av.error  # noqa: PLC0415 - optional extra

    decoded = False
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
            decoded = True
            yield frame
    if not decoded and failure is not None:
        raise failure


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
#: nearly lossless H.264 handed to Video2X instead of a video with reordered frames
PREPARED_CRF = "6"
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


def without_reordering(source: Path, target: Path, check: CheckFn = lambda: None) -> bool:
    """Write ``source`` without reordered frames (B-frames) to ``target`` (blocking).

    A decoder holds reordered frames back until it is flushed at the end of the file.
    Video2X 6.4 does not do that and loses the last one or two frames. ``target`` is a
    Matroska file of nearly lossless H.264 (:data:`PREPARED_CRF`) with the frame times and
    the first audio stream of ``source``. Returns ``False`` without writing anything when
    no frames are reordered.
    """
    if not video_installed():
        raise VideoError(VIDEO_MISSING)
    import av.error  # noqa: PLC0415 - optional extra

    try:
        with av.open(str(source)) as src:
            video = _first_video(src)
            if video is None:
                raise VideoError(f"no video stream: {source.name}")
            if not video.codec_context.has_b_frames:
                return False
            with av.open(str(target), "w", format="matroska") as out:
                _encode_in_order(src, out, video, check)
    except (av.error.FFmpegError, ValueError) as exc:  # ValueError: audio Matroska refuses
        raise VideoError(f"{type(exc).__name__}: {exc}") from exc
    return True


def _encode_in_order(
    src: av.container.InputContainer,
    out: av.container.OutputContainer,
    video: VideoStream,
    check: CheckFn,
) -> None:
    """Encode ``video`` as H.264 without B-frames and copy the first audio stream."""
    audio = _first_audio(src)
    vout = out.add_stream("libx264", rate=video.average_rate or Fraction(25))
    width, height = video.codec_context.width, video.codec_context.height
    # 4:2:0 needs even sizes
    pix_fmt = "yuv444p" if width % 2 or height % 2 else "yuv420p"
    vout.cctx.width, vout.cctx.height, vout.cctx.pix_fmt = width, height, pix_fmt
    vout.cctx.options = {"crf": PREPARED_CRF, "preset": PRESET, "bf": "0"}
    vout.codec_context.time_base = video.time_base
    aout = out.add_stream_from_template(audio) if audio is not None else None
    last_pts: int | None = None
    for packet in src.demux(*[s for s in (video, audio) if s is not None]):
        check()
        # the stream, not ``stream_index``: PyAV 19.1 numbers every flush packet 0
        if packet.stream is video:
            for frame in video.decode(packet):
                pts = frame.pts if frame.pts is not None else (last_pts or 0) + 1
                last_pts = pts if last_pts is None else max(last_pts + 1, pts)
                picture = frame.reformat(format=pix_fmt)
                picture.pts, picture.time_base = last_pts, video.time_base
                picture.pict_type = 0  # the encoder chooses, not the source
                out.mux(vout.encode(picture))
        elif aout is not None and packet.dts is not None:
            packet.stream = aout
            out.mux(packet)
    out.mux(vout.encode(None))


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
