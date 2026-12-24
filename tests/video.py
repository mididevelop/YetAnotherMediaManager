"""Tiny real video files for tests (needs the ``video`` extra)."""

from fractions import Fraction
from pathlib import Path

import numpy as np
import pytest

# suffix -> (container format, encoder); every one is bundled with PyAV's ffmpeg
VIDEO_FORMATS = {
    ".mp4": ("mp4", "libx264"),
    ".avi": ("avi", "mpeg4"),
    ".mkv": ("matroska", "mpeg4"),
    ".webm": ("webm", "libvpx"),
    ".flv": ("flv", "flv1"),
    ".wmv": ("asf", "wmv2"),
    ".mpg": ("mpeg", "mpeg1video"),
}


def make_video(
    path: Path,
    *,
    seconds: float = 1.0,
    size: tuple[int, int] = (64, 48),
    fps: int = 25,
    codec: str | None = None,
) -> Path:
    """Write a short video whose frames fade from black to red; the format follows the suffix.

    ``codec`` replaces the suffix's default encoder (e.g. H.264 in a ``.mkv``).
    """
    av = pytest.importorskip("av")
    container_format, default_codec = VIDEO_FORMATS[path.suffix.lower()]
    codec = codec or default_codec
    width, height = size
    frames = max(2, round(seconds * fps))
    with av.open(str(path), "w", format=container_format) as container:
        stream = container.add_stream(codec, rate=Fraction(fps))
        stream.cctx.width, stream.cctx.height, stream.cctx.pix_fmt = width, height, "yuv420p"
        for index in range(frames):
            pixels = np.zeros((height, width, 3), dtype=np.uint8)
            pixels[..., 0] = 255 * index // (frames - 1)
            for packet in stream.encode(av.VideoFrame.from_ndarray(pixels, format="rgb24")):
                container.mux(packet)
        for packet in stream.encode():
            container.mux(packet)
    return path
