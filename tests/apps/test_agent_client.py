"""The video loop of the agent client rides out an agent that does not answer for a while."""

import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from yamm.apps.upscaler.remote import AgentClient, AgentUnreachableError
from yamm.apps.upscaler.runner import UpscaleError


def _client(answers: Iterator[dict[str, Any] | None], calls: dict[str, int]) -> AgentClient:
    """Return a client whose agent gives ``answers`` (``None``: no answer) to each look."""

    class Fake(AgentClient):
        def submit_video(self, source: Path, factor: int) -> str:
            return "task"

        def video_state(self, task_id: str) -> dict[str, Any]:
            calls["looks"] += 1
            if (answer := next(answers)) is None:
                raise AgentUnreachableError("upscale agent x not reachable: timed out")
            return answer

        def download_video(self, task_id: str, output: Path) -> None:
            output.write_bytes(b"video")

        def cancel_video(self, task_id: str) -> None:
            calls["cancelled"] += 1

    return Fake("http://agent")


def test_a_look_without_answer_is_repeated(tmp_path: Path) -> None:
    source, output = tmp_path / "in.mp4", tmp_path / "out.mp4"
    source.write_bytes(b"video")
    calls = {"looks": 0, "cancelled": 0}
    answers = iter([{"state": "running", "fraction": 0.5}, None, None, {"state": "done"}])
    _client(answers, calls).upscale_video(
        source, output, 2, lambda _f: None, threading.Event(), poll=0.0
    )
    assert output.read_bytes() == b"video"
    assert calls == {"looks": 4, "cancelled": 0}


def test_an_agent_silent_for_too_long_fails_the_video(tmp_path: Path) -> None:
    source = tmp_path / "in.mp4"
    source.write_bytes(b"video")
    calls = {"looks": 0, "cancelled": 0}
    answers = iter([{"state": "running"}] + [None] * 1000)
    with pytest.raises(AgentUnreachableError):
        _client(answers, calls).upscale_video(
            source,
            tmp_path / "out.mp4",
            2,
            lambda _f: None,
            threading.Event(),
            poll=0.001,
            stall=0.05,
        )
    assert calls["cancelled"] == 1


def test_a_failed_task_is_not_repeated(tmp_path: Path) -> None:
    source = tmp_path / "in.mp4"
    source.write_bytes(b"video")
    calls = {"looks": 0, "cancelled": 0}
    answers = iter([{"state": "failed", "error": "video2x failed"}])
    with pytest.raises(UpscaleError, match="video2x failed"):
        _client(answers, calls).upscale_video(
            source, tmp_path / "out.mp4", 2, lambda _f: None, threading.Event(), poll=0.0
        )
    assert calls == {"looks": 1, "cancelled": 1}
