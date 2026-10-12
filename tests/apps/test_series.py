"""Series detection rules without a database."""

from datetime import datetime, timedelta

from yamm.apps.thumbnail_viewer.series import (
    Candidate,
    DetectOptions,
    cosine_distance,
    propose_ai,
    propose_by_time,
    time_runs,
)

START = datetime(2026, 10, 11, 14, 0, 0)


def _shot(n: int, seconds: float, *, camera: str | None = "D7500", **kw: object) -> Candidate:
    return Candidate(
        id=n,
        folder=str(kw.pop("folder", "/pics")),
        filename=f"img{n}.jpg",
        path=f"/pics/img{n}.jpg",
        taken_at=START + timedelta(seconds=seconds),
        camera=camera,
        **kw,  # type: ignore[arg-type]
    )


def _ai(n: int, minutes: float, *, seed: int, prompt: str = "p", **kw: object) -> Candidate:
    created = START + timedelta(minutes=minutes)
    return Candidate(
        id=n,
        folder="/ai",
        filename=f"gen{n}.png",
        path=f"/ai/gen{n}.png",
        taken_at=created,
        camera=None,
        has_prompt=True,
        model=str(kw.pop("model", "sdxl")),
        prompt_hash=prompt,
        seed=seed,
        generated_at=created,
        width=1024,
        height=1024,
        **kw,  # type: ignore[arg-type]
    )


def test_bursts_split_by_time_camera_and_folder() -> None:
    images = [
        _shot(1, 0),
        _shot(2, 0.5),
        _shot(3, 1.5),
        _shot(4, 10),  # pause: a new burst of one, no series
        _shot(5, 11, camera="EOS R"),  # other camera
        _shot(6, 30),
        _shot(7, 31),
        _shot(8, 31, folder="/other"),
    ]
    options = DetectOptions(max_distance=None, min_images=2)
    proposals = propose_by_time(time_runs(images, options), {}, options)
    assert [(p.kind, p.image_ids) for p in proposals] == [("camera", [1, 2, 3]), ("camera", [6, 7])]
    assert proposals[0].name == "D7500 · 11.10.2026 14:00:00"
    # by default a series needs three images
    options = DetectOptions(max_distance=None)
    proposals = propose_by_time(time_runs(images, options), {}, options)
    assert [p.image_ids for p in proposals] == [[1, 2, 3]]


def test_cover_is_the_best_rated_image_not_rejected() -> None:
    images = [_shot(1, 0), _shot(2, 1, rating=5, rejected=True), _shot(3, 2, rating=4)]
    options = DetectOptions(max_distance=None)
    (proposal,) = propose_by_time(time_runs(images, options), {}, options)
    assert proposal.cover_id == 3


def test_look_splits_a_burst_and_is_required_without_camera() -> None:
    near, far = [1.0, 0.0], [0.0, 1.0]
    images = [_shot(1, 0), _shot(2, 1), _shot(3, 2), _shot(4, 3)]
    embeddings = {"/pics/img1.jpg": near, "/pics/img2.jpg": near, "/pics/img3.jpg": far}
    options = DetectOptions(max_distance=0.1, min_images=2)
    proposals = propose_by_time(time_runs(images, options), embeddings, options)
    # img4 has no embedding: it stays with its neighbour in a burst
    assert [p.image_ids for p in proposals] == [[1, 2], [3, 4]]

    plain = [_shot(n, n * 60, camera=None) for n in (1, 2, 3, 4)]
    proposals = propose_by_time(time_runs(plain, options), embeddings, options)
    assert [(p.kind, p.image_ids) for p in proposals] == [("similar", [1, 2])]
    assert time_runs(plain, DetectOptions(max_distance=None)) == []


def test_ai_batches_first_then_variations() -> None:
    images = [
        _ai(3, 1, seed=12),
        _ai(1, 0, seed=10),
        _ai(2, 0.5, seed=11),
        _ai(4, 30, seed=13),  # same prompt, but much later
        _ai(5, 31, seed=99, prompt="q"),  # same seed as 6, prompt changed
        _ai(6, 32, seed=99, prompt="r"),
        _ai(7, 33, seed=99, prompt="s", model="flux"),  # other model
    ]
    proposals = propose_ai(images, DetectOptions(min_images=2))
    assert [(p.kind, p.image_ids) for p in proposals] == [
        ("ai_batch", [1, 2, 3]),
        ("ai_variation", [5, 6]),
    ]
    assert proposals[0].name == "Batch · 11.10.2026 14:00 · Seed 10–12"
    assert proposals[1].name == "Variation · Seed 99 · 11.10.2026 14:31"
    assert [p.image_ids for p in propose_ai(images, DetectOptions())] == [[1, 2, 3]]


def test_ai_time_window_can_be_switched_off() -> None:
    images = [
        _ai(1, 0, seed=10),
        _ai(2, 60, seed=11),
        _ai(3, 24 * 60, seed=12),  # a day later
        _ai(4, 0, seed=13, prompt="q"),
    ]
    assert propose_ai(images, DetectOptions()) == []
    (proposal,) = propose_ai(images, DetectOptions(ai_gap=None))
    assert (proposal.kind, proposal.image_ids) == ("ai_batch", [1, 2, 3])


def test_ai_images_are_not_taken_as_bursts() -> None:
    images = [_ai(1, 0, seed=1, prompt="a"), _ai(2, 0, seed=2, prompt="b")]
    options = DetectOptions(max_distance=None)
    assert time_runs(images, options) == []


def test_cosine_distance() -> None:
    assert cosine_distance([1, 0], [2, 0]) == 0
    assert round(cosine_distance([1, 0], [0, 1]), 6) == 1
    assert cosine_distance([0, 0], [1, 0]) == 1
