"""Progress of every job kind read into one shape (:func:`jobs_api.summarise`)."""

from yamm.apps.thumbnail_viewer.jobs_api import Summary, summarise


def test_counters_with_total() -> None:
    folder = {"total": 200, "checked": 50, "imported": 40, "current": "/m/a.jpg"}
    assert summarise(folder) == Summary(50, 200, 0.25, "/m/a.jpg")
    move = {"total": 4, "done": 1, "images": 9}
    assert summarise(move).fraction == 0.25


def test_darktable_step_and_empty_total() -> None:
    summary = summarise({"step": "snapshot", "total": 0, "checked": 0})
    assert summary.phase == "snapshot" and summary.fraction is None


def test_upscale_batch() -> None:
    items = [
        {"status": "done", "command": {"input_path": "/m/1.png"}},
        {"status": "running", "command": {"input_path": "/m/2.png"}},
        {"status": "pending", "command": {"input_path": "/m/3.png"}},
        {"status": "failed", "command": {"input_path": "/m/4.png"}},
    ]
    summary = summarise({"items": items})
    assert (summary.done, summary.total, summary.current) == (2, 4, "/m/2.png")


def test_analysis_captions_and_prompts() -> None:
    analysis = {"phase": "encode", "to_encode": 10, "encoded": 5, "eta_seconds": 12.5}
    assert summarise(analysis) == Summary(5, 10, 0.5, None, "encode", 12.5)
    captions = {"image_ids": [1, 2, 3, 4], "processed": 1, "phase": "running"}
    assert (summarise(captions).done, summarise(captions).total) == (1, 4)
    prompts = {"folders": 8, "folders_done": 2, "files": 100}
    assert summarise(prompts).fraction == 0.25


def test_fraction_given_and_unknown_shapes() -> None:
    assert summarise({"plan": "transcode", "fraction": 0.4}) == Summary(
        fraction=0.4, phase="transcode"
    )
    assert summarise({"fraction": 1.7}).fraction == 1.0
    assert summarise(None) == Summary()
    assert summarise([1, 2]) == Summary()
    assert summarise({"total": True, "done": 1}).total is None
