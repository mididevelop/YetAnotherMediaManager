"""Tiny real video files for tests (needs the ``video`` extra)."""

from fractions import Fraction
from pathlib import Path
from typing import Any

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
    audio: bool = False,
) -> Path:
    """Write a short video whose frames fade from black to red; the format follows the suffix.

    ``codec`` replaces the suffix's default encoder (e.g. H.264 in a ``.mkv``); ``audio``
    adds an AAC track with a tone of the same length.
    """
    av = pytest.importorskip("av")
    container_format, default_codec = VIDEO_FORMATS[path.suffix.lower()]
    codec = codec or default_codec
    width, height = size
    frames = max(2, round(seconds * fps))
    with av.open(str(path), "w", format=container_format) as container:
        stream = container.add_stream(codec, rate=Fraction(fps))
        stream.cctx.width, stream.cctx.height, stream.cctx.pix_fmt = width, height, "yuv420p"
        sound = container.add_stream("aac", rate=44100) if audio else None
        if sound is not None:
            sound.cctx.layout = "mono"
        for index in range(frames):
            pixels = np.zeros((height, width, 3), dtype=np.uint8)
            pixels[..., 0] = 255 * index // (frames - 1)
            for packet in stream.encode(av.VideoFrame.from_ndarray(pixels, format="rgb24")):
                container.mux(packet)
        for packet in stream.encode():
            container.mux(packet)
        if sound is not None:
            _add_tone(av, container, sound, seconds)
    return path


def _add_tone(av: Any, container: Any, stream: Any, seconds: float, rate: int = 44100) -> None:
    """Write ``seconds`` of a 440 Hz tone into the audio ``stream`` of ``container``."""
    size = 1024
    samples = round(seconds * rate)
    for start in range(0, samples, size):
        count = min(size, samples - start)
        wave = np.sin(2 * np.pi * 440 * np.arange(start, start + count) / rate) * 0.3
        frame = av.AudioFrame.from_ndarray(
            wave.astype(np.float32).reshape(1, -1), format="fltp", layout="mono"
        )
        frame.sample_rate, frame.pts = rate, start
        for packet in stream.encode(frame):
            container.mux(packet)
    for packet in stream.encode():
        container.mux(packet)
