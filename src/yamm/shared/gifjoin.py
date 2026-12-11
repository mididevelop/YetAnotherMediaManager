"""Join animated GIF snippets into one GIF.

Snippets of a longer GIF carry no hint where they belong. Cut at a frame boundary, the last
frame of one snippet looks like the next frame of the video, so it is close to the first frame
of its successor: :func:`boundary_cost` measures that on tiny grey thumbnails, in units of the
frame-to-frame change inside the snippets (a fast scene tolerates a bigger jump than a slow
one). :func:`order_snippets` picks the order with the lowest total cost and flags the seams it
is unsure of. The result is only a proposal; :func:`merge_gifs` writes the confirmed order.

Pillow only, no further dependency.
"""

import io
import itertools
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageSequence

#: side of the grey thumbnails the boundaries are compared on
SIDE = 48
#: frames taken from each end of a snippet
EDGE_FRAMES = 3
#: up to this many snippets every order is tried, above it a greedy search with 2-opt
EXHAUSTIVE_LIMIT = 8
#: a seam counts as sure when its cost is at most this (in units of the frames' own change)...
SURE_COST = 2.5
#: ...and at most this fraction of the best other connection of the same two snippets
SURE_RATIO = 0.67
#: keeps a still scene (no change between frames) from dividing by zero
_EPSILON = 0.5

type Grey = list[int]
type ProgressFn = Callable[[float], None]
type CheckFn = Callable[[], None]


class GifJoinError(OSError):
    """A GIF cannot be read, is not animated, or does not fit the others."""


@dataclass(frozen=True, slots=True)
class Edges:
    """What :func:`order_snippets` needs to know about one snippet."""

    size: tuple[int, int]
    frames: int
    #: total running time in milliseconds
    duration: int
    #: first and last frames as grey thumbnails
    head: tuple[Grey, ...]
    tail: tuple[Grey, ...]
    #: mean change from one frame to the next, measured on ``head`` and ``tail``
    step: float


@dataclass(frozen=True, slots=True)
class Seam:
    """The join between two neighbouring snippets of a proposal."""

    first: int
    second: int
    cost: float
    sure: bool


@dataclass(frozen=True, slots=True)
class Proposal:
    """A proposed order (indices into the snippets given) and its seams."""

    order: tuple[int, ...]
    seams: tuple[Seam, ...]


def _grey(frame: Image.Image) -> Grey:
    # one byte per pixel in mode "L"
    return list(frame.convert("L").resize((SIDE, SIDE), Image.Resampling.BILINEAR).tobytes())


def _distance(a: Grey, b: Grey) -> float:
    return sum(abs(x - y) for x, y in zip(a, b, strict=True)) / len(a)


def _step(frames: Sequence[Grey]) -> list[float]:
    return [_distance(a, b) for a, b in itertools.pairwise(frames)]


def read_edges(path: Path) -> Edges:
    """Read the size, length and the first and last frames of an animated GIF.

    Raises :class:`GifJoinError` for files that are no GIF, not animated or unreadable.
    """
    try:
        with Image.open(path) as image:
            if image.format != "GIF":
                raise GifJoinError(f"{path.name}: kein GIF")
            count = getattr(image, "n_frames", 1)
            if count < 2:
                raise GifJoinError(f"{path.name}: nicht animiert")
            keep = min(EDGE_FRAMES, count)
            head: list[Grey] = []
            tail: list[Grey] = []
            duration = 0
            for index in range(count):
                image.seek(index)
                duration += int(image.info.get("duration", 0))
                if index < keep:
                    head.append(_grey(image))
                if index >= count - keep:
                    tail.append(_grey(image))
            steps = _step(head) + _step(tail)
            return Edges(
                size=image.size,
                frames=count,
                duration=duration,
                head=tuple(head),
                tail=tuple(tail),
                step=sum(steps) / len(steps),
            )
    except GifJoinError:
        raise
    except (OSError, ValueError, EOFError) as exc:
        raise GifJoinError(f"{path.name}: {exc}") from exc


def edge_frame(path: Path, *, last: bool, size: int) -> bytes:
    """Return the first or last frame of a GIF as WebP bytes, at most ``size`` pixels wide/high."""
    try:
        with Image.open(path) as image:
            if image.format != "GIF":
                raise GifJoinError(f"{path.name}: kein GIF")
            image.seek(getattr(image, "n_frames", 1) - 1 if last else 0)
            frame = image.convert("RGB")
    except GifJoinError:
        raise
    except (OSError, ValueError, EOFError) as exc:
        raise GifJoinError(f"{path.name}: {exc}") from exc
    frame.thumbnail((size, size))
    out = io.BytesIO()
    frame.save(out, format="WEBP", quality=85)
    return out.getvalue()


def boundary_cost(first: Edges, second: Edges) -> float:
    """Return how badly ``second`` would follow ``first`` (0: a perfect continuation).

    The smaller of two distances from the first frame of ``second`` counts: to the last frame
    of ``first`` and to that frame carried on by one step of the motion. Both are divided by
    the usual change between frames.
    """
    last, before = first.tail[-1], first.tail[-2]
    start = second.head[0]
    jump = _distance(last, start)
    carried = sum(abs(2 * a - b - c) for a, b, c in zip(last, before, start, strict=True))
    unit = (first.step + second.step) / 2 + _EPSILON
    return min(jump, carried / len(last)) / unit


def _path_cost(order: Sequence[int], costs: list[list[float]]) -> float:
    return sum(costs[a][b] for a, b in itertools.pairwise(order))


def _greedy(count: int, costs: list[list[float]]) -> tuple[int, ...]:
    best: tuple[float, list[int]] | None = None
    for start in range(count):
        order = [start]
        left = set(range(count)) - {start}
        while left:
            nearest = min(left, key=lambda j, tail=order[-1]: costs[tail][j])
            order.append(nearest)
            left.remove(nearest)
        total = _path_cost(order, costs)
        if best is None or total < best[0]:
            best = (total, order)
    assert best is not None
    order = best[1]
    improved = True
    while improved:
        improved = False
        for i, j in itertools.combinations(range(count), 2):
            trial = order[:i] + order[i : j + 1][::-1] + order[j + 1 :]
            if _path_cost(trial, costs) < _path_cost(order, costs) - 1e-9:
                order, improved = trial, True
    return tuple(order)


def _best_order(count: int, costs: list[list[float]]) -> tuple[int, ...]:
    if count > EXHAUSTIVE_LIMIT:
        return _greedy(count, costs)
    return min(itertools.permutations(range(count)), key=lambda order: _path_cost(order, costs))


def order_snippets(snippets: Sequence[Edges]) -> Proposal:
    """Propose the order of ``snippets`` and say which seams look sure."""
    count = len(snippets)
    if count < 2:
        raise GifJoinError("mindestens zwei GIFs nötig")
    costs = [
        [boundary_cost(a, b) if i != j else float("inf") for j, b in enumerate(snippets)]
        for i, a in enumerate(snippets)
    ]
    order = _best_order(count, costs)
    seams: list[Seam] = []
    for first, second in itertools.pairwise(order):
        cost = costs[first][second]
        others = [costs[first][j] for j in range(count) if j not in {first, second}]
        others += [costs[i][second] for i in range(count) if i not in {first, second}]
        sure = cost <= SURE_COST and (not others or cost <= SURE_RATIO * min(others))
        seams.append(Seam(first, second, round(cost, 2), sure))
    return Proposal(order, tuple(seams))


def _frames(
    paths: Sequence[Path], transparent: bool, check: CheckFn, step: Callable[[], None]
) -> Iterator[Image.Image]:
    mode = "RGBA" if transparent else "RGB"
    for path in paths:
        with Image.open(path) as image:
            for frame in ImageSequence.Iterator(image):
                check()
                out = frame.convert(mode)
                out.info["duration"] = int(frame.info.get("duration", 100))
                step()
                yield out


def merge_gifs(
    paths: Sequence[Path],
    target: Path,
    on_progress: ProgressFn | None = None,
    check: CheckFn | None = None,
) -> int:
    """Write the frames of ``paths``, in this order, to the GIF ``target``; return its size.

    The snippets must have the same pixel size. ``check`` is called per frame and may raise
    to stop; the file appears under its name only when complete.
    """
    check = check or (lambda: None)
    if len(paths) < 2:
        raise GifJoinError("mindestens zwei GIFs nötig")
    total, loop, transparent = 0, 0, False
    size: tuple[int, int] | None = None
    for index, path in enumerate(paths):
        try:
            with Image.open(path) as image:
                if image.format != "GIF":
                    raise GifJoinError(f"{path.name}: kein GIF")
                if size is not None and image.size != size:
                    raise GifJoinError(
                        f"{path.name}: Größe {image.size[0]}×{image.size[1]} statt "
                        f"{size[0]}×{size[1]}"
                    )
                if index == 0:
                    size = image.size
                    loop = int(image.info.get("loop", 0))
                transparent = transparent or "transparency" in image.info
                total += getattr(image, "n_frames", 1)
        except (OSError, ValueError, EOFError) as exc:
            if isinstance(exc, GifJoinError):
                raise
            raise GifJoinError(f"{path.name}: {exc}") from exc
    done = 0

    def step() -> None:
        nonlocal done
        done += 1
        if on_progress:
            on_progress(min(done / total, 1.0))

    frames = _frames(paths, transparent, check, step)
    part = target.with_name(target.name + ".tmp")
    try:
        first = next(frames)
        first.save(
            part,
            format="GIF",
            save_all=True,
            append_images=frames,
            loop=loop,
            disposal=2,
        )
        part.replace(target)
    except (OSError, ValueError) as exc:
        raise GifJoinError(f"{target.name}: {exc}") from exc
    finally:
        part.unlink(missing_ok=True)
    return target.stat().st_size
