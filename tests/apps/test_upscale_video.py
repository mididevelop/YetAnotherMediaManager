"""Upscaling videos with Video2X: target size, command, runner (fake ``video2x``)."""

import threading
from pathlib import Path

import pytest

from tests.fakes import write_fake_video2x
from tests.video import make_video
from yamm.apps.upscaler import UpscaleError
from yamm.apps.upscaler.video import (
    Video2xCommand,
    VideoTarget,
    parse_progress,
    run_video2x,
    video2x_from_config,
    video_target,
)

pytest.importorskip("av")


@pytest.mark.parametrize(
    ("size", "target"),
    [
        ((640, 360), VideoTarget(2, 1280, 720)),  # exactly twice
        ((500, 281), VideoTarget(4, 1280, 720)),  # 2000 x 1124, scaled down, height even
        ((854, 480), VideoTarget(2, 1280, 720)),
        ((360, 640), VideoTarget(2, 720, 1280)),  # portrait: the long side counts
        ((300, 200), VideoTarget(4, 1200, 800)),  # 4 is the largest factor
        ((639, 359), VideoTarget(4, 1280, 720)),
        ((1280, 720), None),
        ((1920, 1080), None),
        ((720, 1280), None),
    ],
)
def test_video_target(size: tuple[int, int], target: VideoTarget | None) -> None:
    assert video_target(*size) == target


def test_video_target_with_another_side() -> None:
    assert video_target(640, 360, max_side=1920) == VideoTarget(4, 1920, 1080)
    # very small: 620 x 348 with x2 falls short of 640, x4 is scaled down
    assert video_target(310, 174, max_side=640) == VideoTarget(4, 640, 360)
    assert video_target(320, 180, max_side=640) == VideoTarget(2, 640, 360)
    assert video_target(640, 360, max_side=640) is None
    with pytest.raises(ValueError, match="invalid video size"):
        video_target(0, 10)


def test_command() -> None:
    command = Video2xCommand(Path("/v/in.mp4"), Path("/v/out.mkv"), 4, Path("video2x.exe"))
    assert command.to_args(lambda p: f"W:{p}") == [
        "video2x.exe",
        "-i", "W:/v/in.mp4",
        "-o", "W:/v/out.mkv",
        "-p", "realesrgan",
        "--realesrgan-model", "realesr-animevideov3",
        "-s", "4",
        "-d", "0",
        "-c", "libx264",
        "-e", "crf=12",
        "-e", "preset=veryfast",
    ]  # fmt: skip
    with pytest.raises(ValueError, match="factor"):
        Video2xCommand(Path("a"), Path("b"), 3)


def test_command_from_config() -> None:
    section = {"Video2xBinary": "C:/V/video2x.exe", "VideoModel": "m", "GpuId": "1"}
    command = video2x_from_config(section, Path("a"), Path("b"), 2)
    assert (command.binary, command.model, command.gpu_id) == (Path("C:/V/video2x.exe"), "m", 1)


def test_parse_progress() -> None:
    assert parse_progress("\x1b[Kframe=3/50 (6.00%); fps=inf\rframe=12/48 (25%)") == 0.25
    assert parse_progress("[info] Video2X version 6.4.0") is None
    assert parse_progress("frame=0/0") is None


def test_run_video2x(tmp_path: Path) -> None:
    binary = write_fake_video2x(tmp_path)
    make_video(tmp_path / "in.mp4", seconds=1, size=(32, 18), codec="mpeg4")  # no B-frames
    progress: list[float] = []
    out = tmp_path / "out" / "in.mkv"
    run_video2x(Video2xCommand(tmp_path / "in.mp4", out, 2, binary), progress.append)
    assert out.is_file()  # exit code 9 with the success line counts as success
    assert progress and progress[-1] == 1.0 and progress == sorted(progress)

    make_video(tmp_path / "broken.mp4", seconds=1, size=(32, 18))
    with pytest.raises(UpscaleError, match=r"exit code 1.*Could not open input"):
        run_video2x(Video2xCommand(tmp_path / "broken.mp4", tmp_path / "b.mkv", 2, binary))
    with pytest.raises(UpscaleError, match="input does not exist"):
        run_video2x(Video2xCommand(tmp_path / "nope.mp4", tmp_path / "n.mkv", 2, binary))


def test_cancelling_stops_video2x(tmp_path: Path) -> None:
    binary = write_fake_video2x(tmp_path)
    make_video(tmp_path / "slow.mp4", seconds=1, size=(32, 18))
    cancelled = threading.Event()
    out = tmp_path / "slow.mkv"
    started: list[float] = []

    def progress(fraction: float) -> None:
        started.append(fraction)
        cancelled.set()

    with pytest.raises(UpscaleError, match="cancelled"):
        run_video2x(Video2xCommand(tmp_path / "slow.mp4", out, 2, binary), progress, cancelled)
    assert started and started[-1] < 1.0
    assert not out.exists()
