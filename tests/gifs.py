"""Animated GIFs for tests: one long clip cut into snippets."""

import math
from collections.abc import Sequence
from pathlib import Path

from PIL import Image, ImageDraw


def moving_frames(count: int, size: tuple[int, int] = (96, 64)) -> list[Image.Image]:
    """Return ``count`` frames of a disc on a wandering path over a slowly changing ground.

    Every frame differs from its neighbours a little, so a cut anywhere is a smooth
    continuation and only the true successor fits.
    """
    width, height = size
    frames: list[Image.Image] = []
    for index in range(count):
        turn = index / count
        ground = (int(40 + 150 * turn), int(200 - 120 * turn), int(60 + 100 * math.sin(3 * turn)))
        frame = Image.new("RGB", size, ground)
        draw = ImageDraw.Draw(frame)
        x = width * (0.15 + 0.7 * (0.5 + 0.5 * math.sin(9 * turn)))
        y = height * (0.2 + 0.6 * (0.5 + 0.5 * math.cos(5 * turn)))
        radius = 6 + 3 * math.sin(12 * turn)
        draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=(250, 250, 40))
        draw.rectangle((0, 0, int(width * turn), 3), fill=(255, 255, 255))
        frames.append(frame)
    return frames


def write_gif(
    path: Path, frames: Sequence[Image.Image], durations: Sequence[int] | None = None, loop: int = 0
) -> Path:
    """Write ``frames`` as an animated GIF (100 ms per frame unless ``durations`` is given)."""
    durations = durations or [100] * len(frames)
    frames[0].save(
        path,
        format="GIF",
        save_all=True,
        append_images=list(frames[1:]),
        duration=list(durations),
        loop=loop,
        disposal=2,
    )
    return path


def cut_gifs(
    directory: Path, cuts: Sequence[int], *, count: int = 60, gap: int = 0, stem: str = "part"
) -> list[Path]:
    """Cut one clip of ``count`` frames at ``cuts`` and write the snippets, in clip order.

    ``gap`` frames after each cut are left out. Durations vary by frame so they can be checked.
    """
    frames = moving_frames(count)
    durations = [20 + 10 * (index % 4) for index in range(count)]
    bounds = [0, *cuts, count]
    paths: list[Path] = []
    for number, (start, end) in enumerate(zip(bounds, bounds[1:], strict=False)):
        start += gap if number else 0
        paths.append(
            write_gif(directory / f"{stem}{number}.gif", frames[start:end], durations[start:end])
        )
    return paths
