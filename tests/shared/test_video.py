"""Video files: suffixes, metadata and poster frames."""

from fractions import Fraction
from pathlib import Path

import pytest
from PIL import Image

from tests.video import VIDEO_FORMATS, make_video
from yamm.shared.files import is_image, is_media, is_video, iter_media
from yamm.shared.media import file_info
from yamm.shared.thumbnails import ensure_thumbnail
from yamm.shared.video import (
    DIM_SHARE,
    PlaybackPlan,
    VideoError,
    convert_for_playback,
    dark_share,
    encode_scaled,
    playback_plan,
    poster_frame,
    probe,
    without_reordering,
)


def test_suffixes() -> None:
    assert is_video(Path("a.MKV")) and not is_image(Path("a.MKV"))
    assert is_media(Path("a.mp4")) and is_media(Path("a.png"))
    assert not is_media(Path("a.json")) and not is_video(Path("a.gif"))


def test_iter_media_lists_images_and_videos(tmp_path: Path) -> None:
    for name in ("a.png", "b.mp4", "c.json"):
        (tmp_path / name).write_bytes(b"x")
    assert [p.name for p in iter_media(tmp_path)] == ["a.png", "b.mp4"]


@pytest.mark.parametrize("suffix", sorted(VIDEO_FORMATS))
def test_probe_and_poster(tmp_path: Path, suffix: str) -> None:
    video = make_video(tmp_path / f"clip{suffix}", seconds=2, size=(64, 48))
    meta = probe(video)
    assert (meta.width, meta.height) == (64, 48)
    assert meta.duration == pytest.approx(2, abs=1)  # MPEG-PS only estimates its length
    poster = poster_frame(video)
    assert poster.size == (64, 48)


def test_unreadable_video(tmp_path: Path) -> None:
    broken = tmp_path / "broken.mp4"
    broken.write_bytes(b"not a video at all")
    with pytest.raises(VideoError):
        probe(broken)
    with pytest.raises(VideoError):
        poster_frame(broken)


def test_poster_is_taken_after_the_black_first_frame(tmp_path: Path) -> None:
    video = make_video(tmp_path / "clip.mp4", seconds=4)
    assert poster_frame(video).getpixel((0, 0))[0] > 0


def test_poster_skips_a_dim_opening(tmp_path: Path) -> None:
    # the clip fades in from black: a tenth into it the frame is still dim
    video = make_video(tmp_path / "clip.mp4", seconds=4)
    poster = poster_frame(video)
    assert dark_share(poster) < DIM_SHARE
    assert poster.getpixel((0, 0))[0] > 90


def test_poster_at_a_chosen_time(tmp_path: Path) -> None:
    video = make_video(tmp_path / "clip.mp4", seconds=4)
    assert poster_frame(video, at=3.9).getpixel((0, 0))[0] > 230
    assert poster_frame(video, at=0).getpixel((0, 0))[0] < 10  # dim, but chosen


def test_dark_share() -> None:
    assert dark_share(Image.new("RGB", (100, 100))) == 1
    half = Image.new("RGB", (100, 100), "white")
    half.paste((0, 0, 0), (0, 0, 100, 50))
    assert dark_share(half) == pytest.approx(0.5)


def _webm_with_misleading_index(path: Path, frames: int = 100) -> Path:
    """VP8 with a single keyframe whose index also lists delta frames.

    Every block claims to be a keyframe, so the muxer indexes delta frames and a seek
    lands on one; the decoder then refuses it (``InvalidDataError``) like some real clips.
    """
    av = pytest.importorskip("av")
    np = pytest.importorskip("numpy")
    rng = np.random.default_rng(1)
    with av.open(str(path), "w", format="webm") as container:
        options = {"g": "1000", "keyint_min": "1000", "auto-alt-ref": "0"}
        stream = container.add_stream("libvpx", rate=Fraction(25), options=options)
        stream.cctx.width, stream.cctx.height, stream.cctx.pix_fmt = 64, 48, "yuv420p"
        for index in range(frames):
            pixels = rng.integers(0, 255, (48, 64, 3), dtype=np.uint8)
            pixels[..., 0] = 255 * index // (frames - 1)
            for packet in stream.encode(av.VideoFrame.from_ndarray(pixels, format="rgb24")):
                packet.is_keyframe = True
                container.mux(packet)
        for packet in stream.encode():
            container.mux(packet)
    return path


def test_poster_of_a_video_whose_seek_lands_on_a_delta_frame(tmp_path: Path) -> None:
    video = _webm_with_misleading_index(tmp_path / "clip.webm")
    poster = poster_frame(video)
    assert poster.size == (64, 48)
    # decoded from the start up to a tenth of the clip, not the first frame
    assert poster.getpixel((0, 0))[0] > 0


def test_video_thumbnail_is_a_poster_webp(tmp_path: Path) -> None:
    video = make_video(tmp_path / "clip.avi", size=(160, 90))
    thumb = ensure_thumbnail(video, tmp_path / "cache" / "clip_32.webp", (32, 32))
    assert thumb.created and not thumb.truncated
    with Image.open(thumb.path) as img:
        assert img.format == "WEBP" and max(img.size) == 32
    assert not ensure_thumbnail(video, thumb.path, (32, 32)).created


def test_unreadable_video_has_no_thumbnail(tmp_path: Path) -> None:
    broken = tmp_path / "broken.mkv"
    broken.write_bytes(b"\x00" * 64)
    target = tmp_path / "cache" / "broken_32.webp"
    with pytest.raises(OSError):
        ensure_thumbnail(broken, target, (32, 32))
    assert not target.exists()


def test_file_info_of_a_video(tmp_path: Path) -> None:
    info = file_info(make_video(tmp_path / "clip.webm", size=(64, 48)))
    assert (info.width, info.height) == (64, 48)


def _frames(path: Path) -> tuple[list[str], int]:
    import av

    with av.open(str(path)) as container:
        codecs = [s.codec_context.name for s in container.streams]
        return codecs, sum(1 for _ in container.decode(video=0))


@pytest.mark.parametrize(
    ("suffix", "codec", "plan"),
    [
        (".mp4", None, PlaybackPlan.NATIVE),
        (".webm", None, PlaybackPlan.NATIVE),
        (".mkv", "libx264", PlaybackPlan.REMUX),
        (".mkv", None, PlaybackPlan.TRANSCODE),
        (".avi", None, PlaybackPlan.TRANSCODE),
        (".flv", None, PlaybackPlan.TRANSCODE),
        (".wmv", None, PlaybackPlan.TRANSCODE),
        (".mpg", None, PlaybackPlan.TRANSCODE),
    ],
)
def test_playback_plan(tmp_path: Path, suffix: str, codec: str | None, plan: PlaybackPlan) -> None:
    video = make_video(tmp_path / f"v{suffix}", codec=codec)
    assert playback_plan(video) is plan
    assert probe(video).playback is plan  # the import decides it with the metadata


@pytest.mark.parametrize(("suffix", "codec"), [(".mkv", "libx264"), (".avi", None), (".wmv", None)])
def test_convert_for_playback_keeps_every_frame(
    tmp_path: Path, suffix: str, codec: str | None
) -> None:
    source = make_video(tmp_path / f"v{suffix}", seconds=2, codec=codec)
    target = tmp_path / "out.mp4"
    shares: list[float] = []
    convert_for_playback(source, target, playback_plan(source), shares.append)
    assert _frames(target) == (["h264"], _frames(source)[1])
    assert playback_plan(target) is PlaybackPlan.NATIVE
    assert shares and shares == sorted(shares) and 0.9 <= shares[-1] <= 1.0


def test_encode_scaled_keeps_the_sound(tmp_path: Path) -> None:
    """Both streams end with a flush packet; PyAV 19.1 numbers both of them 0."""
    import av  # noqa: PLC0415 - video extra

    source = make_video(tmp_path / "v.mkv", seconds=2, codec="libx264", audio=True)
    target = tmp_path / "out.mp4"
    encode_scaled(source, target, (128, 96))
    with av.open(str(target)) as container:
        assert [s.type for s in container.streams] == ["video", "audio"]
        assert (container.streams.video[0].cctx.width, container.streams.video[0].cctx.height) == (
            128,
            96,
        )
    assert _frames(target)[1] == _frames(source)[1]


def test_convert_keeps_the_sound(tmp_path: Path) -> None:
    import av  # noqa: PLC0415 - video extra

    source = make_video(tmp_path / "v.avi", seconds=2, audio=True)
    target = tmp_path / "out.mp4"
    convert_for_playback(source, target, PlaybackPlan.TRANSCODE)
    with av.open(str(target)) as container:
        assert [s.type for s in container.streams] == ["video", "audio"]


def test_convert_can_be_stopped(tmp_path: Path) -> None:
    source = make_video(tmp_path / "v.avi", seconds=2)

    def stop() -> None:
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        convert_for_playback(source, tmp_path / "out.mp4", PlaybackPlan.TRANSCODE, check=stop)


def test_a_native_video_needs_no_conversion(tmp_path: Path) -> None:
    source = make_video(tmp_path / "v.mp4")
    with pytest.raises(ValueError, match="no conversion"):
        convert_for_playback(source, tmp_path / "out.mp4", PlaybackPlan.NATIVE)


@pytest.mark.parametrize("audio", [False, True])
def test_without_reordering_keeps_every_frame_and_its_time(tmp_path: Path, audio: bool) -> None:
    import av  # noqa: PLC0415 - video extra

    def read(path: Path) -> tuple[bool, list[float], float]:
        with av.open(str(path)) as container:
            video = container.streams.video[0]
            frames = list(container.decode(video))
            red = float(frames[-1].to_ndarray(format="rgb24")[..., 0].mean())
            return (
                bool(video.codec_context.has_b_frames),
                [float(f.time or 0) for f in frames],
                red,
            )

    source = make_video(tmp_path / "v.mp4", audio=audio)
    target = tmp_path / "prepared.mkv"
    assert without_reordering(source, target)
    reordered, times, red = read(source)
    assert reordered and len(times) == 25
    prepared = read(target)
    assert not prepared[0]
    assert prepared[1] == pytest.approx(times, abs=0.002)  # Matroska counts milliseconds
    assert prepared[2] == pytest.approx(red, abs=3)  # the last frame is the last one
    with av.open(str(target)) as container:
        kinds = [s.type for s in container.streams]
        assert kinds == (["video", "audio"] if audio else ["video"])
        if audio:
            sound = sum(f.samples for f in container.decode(audio=0)) / 44100
            assert sound == pytest.approx(1.0, abs=0.1)


def test_without_reordering_leaves_other_videos_alone(tmp_path: Path) -> None:
    source = make_video(tmp_path / "v.webm")  # VP8 has no B-frames
    assert not without_reordering(source, tmp_path / "prepared.mkv")
    assert not (tmp_path / "prepared.mkv").exists()
    broken = tmp_path / "broken.mp4"
    broken.write_bytes(b"not a video at all")
    with pytest.raises(VideoError):
        without_reordering(broken, tmp_path / "prepared.mkv")
