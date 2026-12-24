"""Animated GIFs for Video2X: frames into a video, upscaled frames into an animated WebP."""

from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from tests.gifs import moving_frames, write_gif
from yamm.shared.animation import (
    GifTiming,
    encode_webp,
    frame_ms,
    frame_times,
    gif_timing,
    gif_to_video,
    is_animated_gif,
    webp_loop,
)

pytest.importorskip("av")


def _transparent_frames(count: int, size: tuple[int, int] = (63, 47)) -> list[Image.Image]:
    """A red disc wandering over a transparent ground (odd size on purpose)."""
    frames = []
    for index in range(count):
        frame = Image.new("RGBA", size, (0, 0, 0, 0))
        ImageDraw.Draw(frame).ellipse((index * 6, 5, index * 6 + 20, 25), fill=(255, 0, 0, 255))
        frames.append(frame)
    return frames


def _webp_frames(path: Path) -> list[tuple[int, int, Image.Image]]:
    """Return start, length and picture of every frame of an animated WebP."""
    frames = []
    with Image.open(path) as image:
        for index in range(getattr(image, "n_frames", 1)):
            image.seek(index)
            image.load()
            frames.append((image.info["timestamp"], image.info["duration"], image.convert("RGBA")))
    return frames


def _upscale(source: Path, target: Path, factor: int) -> None:
    """Enlarge every frame of ``source`` by ``factor`` (what Video2X does)."""
    import av

    with av.open(str(source)) as src, av.open(str(target), "w", format="matroska") as out:
        frames = list(src.decode(src.streams.video[0]))
        stream = out.add_stream("libx264", rate=25)
        codec = stream.cctx
        codec.width, codec.height = frames[0].width * factor, frames[0].height * factor
        codec.pix_fmt = "yuv420p"
        for number, frame in enumerate(frames):
            big = frame.reformat(width=codec.width, height=codec.height, format="yuv420p")
            big.pts = number
            out.mux(stream.encode(big))
        out.mux(stream.encode())


def test_frame_times_as_browsers_show_them() -> None:
    assert [frame_ms(v) for v in (None, 0, 10, 19, 20, 70)] == [100, 100, 100, 100, 20, 70]


def test_loop_counts() -> None:
    assert [webp_loop(v) for v in (None, 0, 1, 3)] == [1, 0, 2, 4]


def test_frame_times_keep_each_frame_or_spread_evenly() -> None:
    timing = GifTiming((50, 100, 250), 0)
    assert frame_times(timing, 3) == [(0, 50), (50, 100), (150, 250)]
    assert frame_times(timing, 4) == [(0, 100), (100, 100), (200, 100), (300, 100)]
    assert frame_times(timing, 0) == []


def test_still_and_other_files_are_not_animated(tmp_path: Path) -> None:
    still = tmp_path / "still.gif"
    Image.new("RGB", (8, 8), "red").save(still)
    moving = write_gif(tmp_path / "moving.gif", moving_frames(3))
    png = tmp_path / "moving.png"
    png.write_bytes(moving.read_bytes())
    assert not is_animated_gif(still)
    assert is_animated_gif(moving)
    assert not is_animated_gif(png)  # by its suffix
    assert not is_animated_gif(tmp_path / "gone.gif")


def test_a_transparent_gif_becomes_an_animated_webp(tmp_path: Path) -> None:
    durations = [50, 100, 200, 50, 100, 300]
    gif = write_gif(tmp_path / "disc.gif", _transparent_frames(6), durations, loop=0)
    frames, upscaled = tmp_path / "frames.mkv", tmp_path / "up.mkv"

    timing = gif_to_video(gif, frames)
    assert timing == gif_timing(gif) == GifTiming(tuple(durations), 0)
    _upscale(frames, upscaled, 4)
    seen: list[float] = []
    target = tmp_path / "disc_x4.webp.part"
    encode_webp(upscaled, gif, target, (250, 186), seen.append)

    assert seen[-1] == 1.0
    with Image.open(target) as image:
        assert (image.format, image.size, image.info["loop"]) == ("WEBP", (250, 186), 0)
    webp = _webp_frames(target)
    assert [(start, length) for start, length, _ in webp] == [
        (0, 50),
        (50, 100),
        (150, 200),
        (350, 50),
        (400, 100),
        (500, 300),  # the last frame too
    ]
    first = webp[0][2]
    assert first.getpixel((2, 2))[3] == 0  # transparent ground stays transparent
    red, _, _, alpha = first.getpixel((40, 60))
    assert alpha == 255 and red > 200


def test_equal_frames_merged_keep_the_whole_length(tmp_path: Path) -> None:
    frames = _transparent_frames(3)
    frames.append(frames[-1].copy())
    gif = write_gif(tmp_path / "rest.gif", frames, [100, 100, 100, 400], loop=2)
    gif_to_video(gif, tmp_path / "frames.mkv")
    _upscale(tmp_path / "frames.mkv", tmp_path / "up.mkv", 2)
    target = tmp_path / "rest.webp"
    encode_webp(tmp_path / "up.mkv", gif, target, (126, 94))

    webp = _webp_frames(target)
    assert sum(length for _, length, _ in webp) == 700
    with Image.open(target) as image:
        assert image.info["loop"] == 3


def test_an_opaque_gif_stays_opaque(tmp_path: Path) -> None:
    gif = write_gif(tmp_path / "clip.gif", moving_frames(5, (40, 30)))
    gif_to_video(gif, tmp_path / "frames.mkv")
    _upscale(tmp_path / "frames.mkv", tmp_path / "up.mkv", 2)
    target = tmp_path / "clip.webp"
    encode_webp(tmp_path / "up.mkv", gif, target, (80, 60))
    webp = _webp_frames(target)
    assert len(webp) == 5
    assert all(picture.getchannel("A").getextrema() == (255, 255) for _, _, picture in webp)
