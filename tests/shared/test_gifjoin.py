"""Joining GIF snippets: order from the boundary frames, then the merged file."""

import itertools
import random
from pathlib import Path

import pytest
from PIL import Image

from tests.gifs import cut_gifs, moving_frames, write_gif
from yamm.shared.gifjoin import GifJoinError, merge_gifs, order_snippets, read_edges


def _propose(paths: list[Path]) -> tuple[int, ...]:
    return order_snippets([read_edges(p) for p in paths]).order


@pytest.mark.parametrize("gap", [0, 1, 2])
@pytest.mark.parametrize("seed", range(4))
def test_the_order_is_found_again(tmp_path: Path, gap: int, seed: int) -> None:
    paths = cut_gifs(tmp_path, [15, 30, 45], gap=gap)
    shuffled = random.Random(seed).sample(paths, len(paths))
    proposal = order_snippets([read_edges(p) for p in shuffled])
    assert [shuffled[i] for i in proposal.order] == paths


def test_many_snippets_use_the_greedy_search(tmp_path: Path) -> None:
    paths = cut_gifs(tmp_path, list(range(8, 72, 8)), count=72)  # 9 snippets
    shuffled = random.Random(1).sample(paths, len(paths))
    order = _propose(shuffled)
    assert [shuffled[i] for i in order] == paths


def test_unrelated_snippets_are_not_sure(tmp_path: Path) -> None:
    clip = moving_frames(60)
    first = write_gif(tmp_path / "a.gif", clip[:20])
    # a different clip: reversed colours and path
    other = [Image.eval(frame, lambda v: 255 - v) for frame in moving_frames(60)[::-1]]
    second = write_gif(tmp_path / "b.gif", other[:20])
    seam = order_snippets([read_edges(first), read_edges(second)]).seams[0]
    assert not seam.sure


def test_related_snippets_are_sure(tmp_path: Path) -> None:
    paths = cut_gifs(tmp_path, [30])
    proposal = order_snippets([read_edges(p) for p in paths])
    assert proposal.order == (0, 1) and all(seam.sure for seam in proposal.seams)


def test_edges(tmp_path: Path) -> None:
    path = cut_gifs(tmp_path, [30])[0]
    edges = read_edges(path)
    assert edges.size == (96, 64) and edges.frames == 30
    assert edges.duration == sum(20 + 10 * (i % 4) for i in range(30))
    assert len(edges.head) == len(edges.tail) == 3


def test_still_and_foreign_files_are_refused(tmp_path: Path) -> None:
    still = tmp_path / "still.gif"
    Image.new("RGB", (8, 8)).save(still)
    png = tmp_path / "x.png"
    Image.new("RGB", (8, 8)).save(png)
    broken = tmp_path / "broken.gif"
    broken.write_bytes(b"GIF89a-not")
    for path, message in ((still, "nicht animiert"), (png, "kein GIF"), (broken, "broken.gif")):
        with pytest.raises(GifJoinError, match=message):
            read_edges(path)


def test_merge_keeps_frames_durations_and_loop(tmp_path: Path) -> None:
    paths = cut_gifs(tmp_path, [20, 40])
    target = tmp_path / "all.gif"
    shares: list[float] = []
    size = merge_gifs(paths, target, shares.append)
    assert size == target.stat().st_size and not list(tmp_path.glob("*.tmp"))
    assert shares == sorted(shares) and shares[-1] == pytest.approx(1.0)
    with Image.open(target) as merged:
        durations = []
        for index in range(merged.n_frames):
            merged.seek(index)
            durations.append(merged.info["duration"])
        assert merged.n_frames == 60 and merged.info["loop"] == 0
    assert durations == [20 + 10 * (i % 4) for i in range(60)]


def test_merged_frames_follow_the_given_order(tmp_path: Path) -> None:
    paths = cut_gifs(tmp_path, [30])
    swapped = tmp_path / "swapped.gif"
    merge_gifs([paths[1], paths[0]], swapped)
    with Image.open(swapped) as merged, Image.open(paths[1]) as expected:
        merged.seek(0)
        expected.seek(0)
        assert list(merged.convert("RGB").get_flattened_data()) == list(
            expected.convert("RGB").get_flattened_data()
        )


def test_merge_refuses_different_sizes(tmp_path: Path) -> None:
    a = write_gif(tmp_path / "a.gif", moving_frames(10, (64, 48)))
    b = write_gif(tmp_path / "b.gif", moving_frames(10, (96, 64)))
    with pytest.raises(GifJoinError, match="b.gif: Größe 96×64"):
        merge_gifs([a, b], tmp_path / "out.gif")
    assert not (tmp_path / "out.gif").exists()


def test_merge_can_be_stopped(tmp_path: Path) -> None:
    paths = cut_gifs(tmp_path, [30])
    calls = itertools.count()

    def stop() -> None:
        if next(calls) == 5:
            raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        merge_gifs(paths, tmp_path / "out.gif", check=stop)
    assert not list(tmp_path.glob("out.gif*"))
