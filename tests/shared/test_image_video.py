"""Videos from images: frame order, size, fitting and the MP4 encoding."""

import itertools
import math
from pathlib import Path

import pytest
from PIL import Image

from yamm.shared.image_video import (
    FADE_FPS,
    MAX_LONG_EDGE,
    FitMode,
    SequenceSpec,
    VideoSize,
    cut_fps,
    ease,
    encode_sequence,
    fade_frames,
    fit,
    flow_order,
    frame_order,
    hold_frames,
    load_image,
    part_path,
    screen_size,
    video_size,
)
from yamm.shared.video import PlaybackPlan, playback_plan, probe, video_installed

needs_av = pytest.mark.skipif(not video_installed(), reason="needs the video extra")

RED, GREEN, BLUE = (255, 0, 0), (0, 255, 0), (0, 0, 255)


def _image(path: Path, colour: tuple[int, int, int], size: tuple[int, int] = (64, 48)) -> Path:
    Image.new("RGB", size, colour).save(path)
    return path


def _decoded(path: Path) -> list[Image.Image]:
    import av  # noqa: PLC0415 - optional extra

    with av.open(str(path)) as container:
        return [frame.to_image() for frame in container.decode(video=0)]


def _close(pixel: tuple[int, ...], colour: tuple[int, int, int], tolerance: int = 40) -> bool:
    return all(abs(a - b) <= tolerance for a, b in zip(pixel[:3], colour, strict=True))


# -- frame order --------------------------------------------------------------------------


def test_frame_order_runs_once_by_default() -> None:
    assert frame_order(4) == [0, 1, 2, 3]


def test_frame_order_repeats_the_run() -> None:
    assert frame_order(3, 2) == [0, 1, 2, 0, 1, 2]


@pytest.mark.parametrize(
    ("count", "expected"),
    [(4, [0, 1, 2, 3, 2, 1]), (2, [0, 1]), (1, [0])],
)
def test_pingpong_does_not_show_the_ends_twice(count: int, expected: list[int]) -> None:
    assert frame_order(count, pingpong=True) == expected


def test_pingpong_repeated_loops_seamlessly() -> None:
    assert frame_order(3, 2, pingpong=True) == [0, 1, 2, 1, 0, 1, 2, 1]


@pytest.mark.parametrize(("count", "repeat"), [(0, 1), (3, 0), (3, 21)])
def test_frame_order_limits(count: int, repeat: int) -> None:
    with pytest.raises(ValueError):
        frame_order(count, repeat)


def test_hold_gives_every_image_equal_frames() -> None:
    assert frame_order(2, hold=3) == [0, 0, 0, 1, 1, 1]
    assert frame_order(3, 2, pingpong=True, hold=2) == [0, 0, 1, 1, 2, 2, 1, 1] * 2


@pytest.mark.parametrize(("seconds", "frames"), [(0.5, 1), (1, 2), (2.5, 5), (60, 120)])
def test_seconds_per_image_become_held_frames(seconds: float, frames: int) -> None:
    assert hold_frames(seconds) == frames


def test_every_tenth_of_a_second_is_whole_frames() -> None:
    for tenths in range(1, 601):
        seconds = tenths / 10
        fps = cut_fps(seconds)
        assert fps == (2 if tenths % 5 == 0 else 10)
        assert hold_frames(seconds, fps) * 10 == tenths * fps
        assert hold_frames(seconds, FADE_FPS) == tenths * 3


@pytest.mark.parametrize("seconds", [0.1, 61])
def test_seconds_per_image_limits(seconds: float) -> None:
    with pytest.raises(ValueError):
        hold_frames(seconds)
    with pytest.raises(ValueError):
        frame_order(2, hold=0)


# -- size ---------------------------------------------------------------------------------


def test_size_of_the_first_image_is_rounded_to_even_edges() -> None:
    assert video_size((641, 481)) == (640, 480)


def test_size_of_the_first_image_is_never_enlarged() -> None:
    assert video_size((64, 48)) == (64, 48)


def test_long_edge_is_limited() -> None:
    assert video_size((7680, 4320)) == (MAX_LONG_EDGE, 2160)


@pytest.mark.parametrize(
    ("choice", "expected"),
    [(VideoSize.HD, (1280, 720)), (VideoSize.FULL_HD, (1920, 1080)), (VideoSize.UHD, (3840, 2160))],
)
def test_fixed_sizes_set_the_short_edge(choice: VideoSize, expected: tuple[int, int]) -> None:
    assert video_size((1600, 900), choice) == expected


def test_portrait_fixed_size_keeps_its_orientation() -> None:
    assert video_size((900, 1600), VideoSize.FULL_HD) == (1080, 1920)


def test_wide_fixed_size_is_limited_too() -> None:
    width, height = video_size((4200, 1000), VideoSize.UHD)
    assert width == MAX_LONG_EDGE and height == 914


# -- loading and fitting ------------------------------------------------------------------


def test_portrait_image_in_a_landscape_video_gets_black_borders() -> None:
    fitted = fit(Image.new("RGB", (30, 60), RED), (80, 40))
    assert fitted.size == (80, 40)
    assert fitted.getpixel((0, 20)) == (0, 0, 0)
    assert fitted.getpixel((40, 20)) == RED


def test_small_image_is_scaled_up_to_the_video() -> None:
    fitted = fit(Image.new("RGB", (16, 12), BLUE), (64, 48))
    assert fitted.getpixel((0, 0)) == BLUE and fitted.getpixel((63, 47)) == BLUE


def test_transparency_becomes_black(tmp_path: Path) -> None:
    path = tmp_path / "alpha.png"
    image = Image.new("RGBA", (4, 4), (*RED, 255))
    image.putpixel((0, 0), (*RED, 0))
    image.save(path)
    loaded = load_image(path)
    assert loaded.mode == "RGB"
    assert loaded.getpixel((0, 0)) == (0, 0, 0) and loaded.getpixel((3, 3)) == RED


def test_exif_orientation_is_applied(tmp_path: Path) -> None:
    path = tmp_path / "rotated.jpg"
    exif = Image.Exif()
    exif[0x0112] = 6  # rotate 90° clockwise to show
    Image.new("RGB", (60, 30), GREEN).save(path, exif=exif)
    assert load_image(path).size == (30, 60)


# -- encoding -----------------------------------------------------------------------------


@needs_av
def test_sequence_has_one_frame_per_entry(tmp_path: Path) -> None:
    red, blue = _image(tmp_path / "f1.png", RED), _image(tmp_path / "f2.png", BLUE)
    frames = [[red, blue][i] for i in frame_order(2, 3)]
    target = tmp_path / "out.mp4"
    progress: list[tuple[int, str]] = []
    result = encode_sequence(
        SequenceSpec(frames, 12, (64, 48)), target, lambda n, name: progress.append((n, name))
    )
    assert (result.frames, result.seconds, result.unreadable) == (6, 0.5, [])
    decoded = _decoded(target)
    assert len(decoded) == 6
    assert [_close(f.getpixel((32, 24)), RED) for f in decoded] == [True, False] * 3
    assert progress[0] == (1, "f1.png") and progress[-1] == (6, "f2.png")
    assert probe(target).duration == pytest.approx(0.5, abs=0.1)
    assert not part_path(target).exists()


@needs_av
def test_video_plays_in_browsers_and_starts_fast(tmp_path: Path) -> None:
    target = tmp_path / "out.mp4"
    encode_sequence(SequenceSpec([_image(tmp_path / "a.png", RED)] * 3, 25, (64, 48)), target)
    assert playback_plan(target) is PlaybackPlan.NATIVE
    data = target.read_bytes()
    assert data.find(b"moov") < data.find(b"mdat")  # faststart: the index comes first


@needs_av
def test_unreadable_image_repeats_the_frame_before(tmp_path: Path) -> None:
    red = _image(tmp_path / "a.png", RED)
    broken = tmp_path / "b.png"
    broken.write_bytes(b"no image")
    missing = tmp_path / "gone.png"
    target = tmp_path / "out.mp4"
    result = encode_sequence(SequenceSpec([missing, red, broken, broken], 10, (64, 48)), target)
    assert result.unreadable == ["gone.png", "b.png"]
    decoded = _decoded(target)
    assert len(decoded) == 4
    assert _close(decoded[0].getpixel((32, 24)), (0, 0, 0))
    assert all(_close(f.getpixel((32, 24)), RED) for f in decoded[1:])


@needs_av
def test_cancelling_leaves_no_file(tmp_path: Path) -> None:
    frames = [_image(tmp_path / "a.png", RED)] * 10
    target = tmp_path / "out.mp4"
    calls = 0

    class Stop(Exception):
        pass

    def check() -> None:
        nonlocal calls
        calls += 1
        if calls > 3:
            raise Stop

    with pytest.raises(Stop):
        encode_sequence(SequenceSpec(frames, 10, (64, 48)), target, check=check)
    assert not target.exists() and not part_path(target).exists()


@pytest.mark.parametrize(
    ("frames", "fps", "size"),
    [([], 10, (64, 48)), ([Path("a.png")], 0, (64, 48)), ([Path("a.png")], 10, (63, 48))],
)
def test_encoding_limits(
    tmp_path: Path, frames: list[Path], fps: int, size: tuple[int, int]
) -> None:
    with pytest.raises(ValueError):
        encode_sequence(SequenceSpec(frames, fps, size), tmp_path / "out.mp4")


# -- order by similarity ------------------------------------------------------------------


def test_flow_order_puts_alike_images_next_to_each_other() -> None:
    # points on a line, shuffled: the flowing order walks along the line from the first
    positions = [0.0, 0.7, 0.2, 0.9, 0.4, 0.1, 0.5]
    vectors = [[1.0, p] for p in positions]  # the angle grows with p
    order = flow_order(vectors)
    assert order[0] == 0
    walked = [positions[i] for i in order]
    assert walked == sorted(walked)


def _path_cost(order: list[int], vectors: list[list[float]]) -> float:
    def distance(a: list[float], b: list[float]) -> float:
        return 1 - sum(x * y for x, y in zip(a, b, strict=True))

    return sum(distance(vectors[a], vectors[b]) for a, b in itertools.pairwise(order))


def test_flow_order_repairs_the_detour_of_going_to_the_nearest() -> None:
    # on a circle from 0: the nearest (0.4) first, then 0.8, then all the way back to
    # -0.6 is longer than first going to -0.6 and then across to 0.4 and 0.8
    angles = [0.0, 0.4, -0.6, 0.8]
    vectors = [[math.cos(a), math.sin(a)] for a in angles]
    greedy = [0, 1, 3, 2]
    best = min(
        ([0, *rest] for rest in itertools.permutations(range(1, len(angles)))),
        key=lambda order: _path_cost(order, vectors),
    )
    assert _path_cost(best, vectors) < _path_cost(greedy, vectors)
    assert flow_order(vectors) == best


@pytest.mark.parametrize("count", [0, 1, 2])
def test_flow_order_of_few_images_keeps_them(count: int) -> None:
    assert flow_order([[1.0, 0.0]] * count) == list(range(count))


# -- cross-fades --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("fade", "hold", "frames"),
    [(0.6, 60, 18), (0.2, 60, 6), (2.0, 120, 60), (0.5, 30, 15), (0.1, 6, 3)],
)
def test_fade_frames(fade: float, hold: int, frames: int) -> None:
    assert fade_frames(fade, hold) == frames


def test_fades_start_and_end_gently() -> None:
    shares = [ease(step / 10) for step in range(11)]
    assert shares[0] == 0 and shares[5] == 0.5 and shares[10] == 1
    assert shares == sorted(shares)
    steps = [b - a for a, b in zip(shares, shares[1:], strict=False)]
    assert steps[0] < steps[4] and steps[-1] < steps[5]  # slow at both ends


@pytest.mark.parametrize(("fade", "hold"), [(0.05, 50), (0.1, 3), (2.5, 200), (1.0, 40)])
def test_fade_limits(fade: float, hold: int) -> None:
    with pytest.raises(ValueError):
        fade_frames(fade, hold)


def test_held_frames_at_the_fade_rate() -> None:
    assert FADE_FPS == 30  # two refreshes of a 60 Hz screen per frame
    assert hold_frames(2, FADE_FPS) == 60
    assert hold_frames(2.5, FADE_FPS) == 75  # every half second is whole frames
    assert frame_order(2, hold=48) == [0] * 48 + [1] * 48


@needs_av
def test_images_cross_fade_into_each_other(tmp_path: Path) -> None:
    red, blue = _image(tmp_path / "a.png", RED), _image(tmp_path / "b.png", BLUE)
    frames = [[red, blue][i] for i in frame_order(2, hold=10)]
    target = tmp_path / "out.mp4"
    result = encode_sequence(SequenceSpec(frames, 25, (64, 48), fade=4), target)
    assert result.frames == 20
    decoded = [f.getpixel((32, 24)) for f in _decoded(target)]
    assert len(decoded) == 20  # the fade takes its frames from the first image
    assert all(_close(p, RED) for p in decoded[:6])
    mixed = decoded[6:10]
    reds = [p[0] for p in mixed]
    assert reds == sorted(reds, reverse=True) and 30 < reds[0] < 250  # red fades out
    assert not any(_close(p, RED) or _close(p, BLUE) for p in mixed[1:3])
    assert all(_close(p, BLUE) for p in decoded[10:])  # the last image does not fade


@needs_av
def test_fading_videos_have_no_b_frames(tmp_path: Path) -> None:
    import av  # noqa: PLC0415 - optional extra

    red, blue = _image(tmp_path / "a.png", RED), _image(tmp_path / "b.png", BLUE)
    frames = [[red, blue][i] for i in frame_order(2, hold=20)]
    encode_sequence(SequenceSpec(frames, 30, (64, 48), fade=8), tmp_path / "fade.mp4")
    with av.open(str(tmp_path / "fade.mp4")) as video:
        types = {f.pict_type for f in video.decode(video.streams.video[0])}
    assert types and av.video.frame.PictureType.B not in types


@pytest.mark.parametrize(
    ("seconds", "fps", "frames"), [(1.5, 25, 37), (1.25, 30, 37), (0.5, 25, 12)]
)
def test_a_fade_of_half_an_odd_time_is_rounded_into_it(
    seconds: float, fps: int, frames: int
) -> None:
    hold = round(2 * seconds * fps)
    assert fade_frames(seconds, hold, fps) == frames <= hold / 2


# -- slideshow: screen size and fitting ---------------------------------------------------


@pytest.mark.parametrize(
    ("choice", "size"),
    [(VideoSize.HD, (1280, 720)), (VideoSize.FULL_HD, (1920, 1080)), (VideoSize.UHD, (3840, 2160))],
)
def test_screen_sizes_are_16_9(choice: VideoSize, size: tuple[int, int]) -> None:
    assert screen_size(choice) == size


def test_the_first_image_has_no_screen_size() -> None:
    with pytest.raises(ValueError):
        screen_size(VideoSize.FIRST)


def _striped() -> Image.Image:
    """A portrait image: red above, green in the middle, blue below (a third each)."""
    image = Image.new("RGB", (60, 120), GREEN)
    image.paste(RED, (0, 0, 60, 40))
    image.paste(BLUE, (0, 80, 60, 120))
    return image


def test_cover_fills_the_frame_and_cuts_both_sides() -> None:
    frame = fit(_striped(), (160, 80), FitMode.COVER)
    assert frame.size == (160, 80)
    corners = [frame.getpixel(p) for p in ((0, 0), (159, 0), (0, 79), (159, 79))]
    assert all(_close(c, GREEN) for c in corners)  # only the middle is left


def test_blur_shows_the_whole_image_on_a_darker_copy() -> None:
    frame = fit(_striped(), (160, 80), FitMode.BLUR)
    assert frame.size == (160, 80)
    assert _close(frame.getpixel((80, 5)), RED) and _close(frame.getpixel((80, 75)), BLUE)
    for x in (2, 157):  # left and right of the image: neither black nor as bright as it
        assert 60 < frame.getpixel((x, 40))[1] < 200


@pytest.mark.parametrize("mode", list(FitMode))
def test_an_image_of_the_same_shape_fills_the_frame(mode: FitMode) -> None:
    frame = fit(Image.new("RGB", (32, 18), RED), (160, 90), mode)
    assert frame.size == (160, 90) and frame.getpixel((0, 0)) == RED
