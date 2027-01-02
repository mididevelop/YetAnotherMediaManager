"""The captioner's model on the upscale agent: server process, HTTP, fallback to the CPU."""

import dataclasses
import os
import socket
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
import uvicorn
from PIL import Image

from tests.fakes import write_fake_llama_server, write_fake_upscayl
from yamm.apps.captioner.agent import AgentCaptioner
from yamm.apps.captioner.model import ChatCaptioner
from yamm.apps.captioner.settings import CaptionSettings
from yamm.apps.thumbnail_viewer.status_api import Level, agent_check
from yamm.apps.upscaler import agent as agent_module
from yamm.apps.upscaler import llama as llama_module
from yamm.apps.upscaler.agent import create_app
from yamm.apps.upscaler.commands import UpscaleCommand
from yamm.apps.upscaler.llama import ChatRequest, LlamaError, LlamaServer, LlamaSettings
from yamm.apps.upscaler.remote import AgentClient, AgentUnreachableError
from yamm.apps.upscaler.runner import UpscaleError
from yamm.apps.upscaler.settings import UpscalerSettings

MODEL = "org/vlm"


@pytest.fixture
def llama(tmp_path: Path) -> LlamaSettings:
    for name in ("model.gguf", "mmproj.gguf"):
        (tmp_path / name).touch()
    return LlamaSettings(
        MODEL, write_fake_llama_server(tmp_path), tmp_path / "model.gguf", tmp_path / "mmproj.gguf"
    )


def starts(tmp_path: Path) -> list[int]:
    """Return the process ids of the servers started so far."""
    path = tmp_path / "starts"
    return [int(ln.split()[0]) for ln in path.read_text().splitlines()] if path.exists() else []


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


@contextmanager
def running_agent(tmp_path: Path, llama: LlamaSettings | None, token: str | None = None):  # noqa: ANN201
    """Run the agent with a fake Upscayl and ``llama``; yield its address."""
    (tmp_path / "models").mkdir(exist_ok=True)
    (tmp_path / "models" / "upscayl-standard-4x.param").touch()
    settings = UpscalerSettings(
        section={
            "Binary": str(write_fake_upscayl(tmp_path)),
            "ModelsDir": str(tmp_path / "models"),
        },
        agent_token=token,
    )
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    server = uvicorn.Server(
        uvicorn.Config(
            create_app(settings, llama), host="127.0.0.1", port=port, log_level="warning"
        )
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.01)
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        thread.join(5)


@pytest.fixture
def server(llama: LlamaSettings) -> Iterator[LlamaServer]:
    server = LlamaServer(llama)
    yield server
    server.stop()


def test_the_server_starts_once_and_ends_when_idle(
    server: LlamaServer, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert not server.running and starts(tmp_path) == []
    answer = server.chat(ChatRequest("Hallo", 10))
    assert (answer.text, answer.tokens) == ("Hallo|False|0.0", 7)
    assert server.chat(ChatRequest("Bild", 10, image="AAAA")).text == "Bild|True|0.0"
    (pid,) = starts(tmp_path)
    server.stop_if_idle()
    assert server.running
    monkeypatch.setattr(server, "last_used", time.monotonic() - server.settings.idle - 1)
    server.stop_if_idle()
    assert not server.running and not alive(pid)


def test_a_crashed_server_is_started_again(server: LlamaServer, tmp_path: Path) -> None:
    with pytest.raises(LlamaError, match="no answer"):
        server.chat(ChatRequest("die", 10))
    assert server.chat(ChatRequest("wieder", 10)).text.startswith("wieder")
    # a refused question leaves the server running
    with pytest.raises(LlamaError, match="context size"):
        server.chat(ChatRequest("too long", 10))
    assert server.running and len(starts(tmp_path)) == 2


def test_a_server_that_cannot_start_says_why(
    llama: LlamaSettings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "broken.gguf").touch()
    broken = LlamaServer(dataclasses.replace(llama, weights=tmp_path / "broken.gguf"))
    with pytest.raises(LlamaError, match="error loading model: broken"):
        broken.chat(ChatRequest("x", 1))
    assert not broken.running
    missing = dataclasses.replace(llama, projector=tmp_path / "none.gguf")
    assert "none.gguf" in (missing.problem() or "")
    with pytest.raises(LlamaError, match="not found"):
        LlamaServer(missing).chat(ChatRequest("x", 1))
    assert "LlamaBinary" in (dataclasses.replace(llama, binary=tmp_path / "no").problem() or "")
    windows = tmp_path / "llama-server.exe"
    windows.touch()
    assert "natively" in (dataclasses.replace(llama, binary=windows).problem() or "")
    monkeypatch.setattr(llama_module, "START_TIMEOUT", -1.0)
    slow = LlamaServer(llama)
    monkeypatch.setattr(
        llama_module._OPENER, "open", lambda *_a, **_k: (_ for _ in ()).throw(OSError("no"))
    )
    with pytest.raises(LlamaError, match="not ready in time"):
        slow.chat(ChatRequest("x", 1))
    assert not slow.running


def test_agent_settings_of_the_model(tmp_path: Path) -> None:
    assert LlamaSettings.from_config({}) is None
    config: dict[str, Any] = {
        "_base_dir": str(tmp_path),
        "Captions": {"Model": MODEL, "LlamaModel": "m.gguf", "LlamaProjector": "/p.gguf"},
    }
    settings = LlamaSettings.from_config(config)
    assert settings is not None
    assert (settings.weights, settings.projector) == (tmp_path / "m.gguf", Path("/p.gguf"))
    assert settings.binary == Path("llama-server") and settings.device is None
    del config["Captions"]["LlamaProjector"]
    with pytest.raises(ValueError, match="LlamaProjector"):
        LlamaSettings.from_config(config)


def test_upscaling_gets_the_gpu_to_itself(llama: LlamaSettings, tmp_path: Path) -> None:
    Image.new("RGB", (4, 4)).save(tmp_path / "in.png")
    command = UpscaleCommand(tmp_path / "in.png", tmp_path / "out.png", scale=2)
    with running_agent(tmp_path, llama) as url:
        client = AgentClient(url)
        assert client.chat("eins", b"png", max_tokens=5) == ("eins|True|0.0", 7)
        (first,) = starts(tmp_path)
        assert alive(first)
        assert client.run(command, 30).ok
        assert not alive(first)  # unloaded before Upscayl ran
        assert client.chat("zwei", max_tokens=5)[0] == "zwei|False|0.0"
        second = starts(tmp_path)[-1]
        assert alive(second)
    assert not alive(second)  # ends with the agent


def test_a_busy_gpu_refuses_questions(
    llama: LlamaSettings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(agent_module, "CHAT_WAIT", 0.05)
    running, release = threading.Event(), threading.Event()

    async def upscale(command: UpscaleCommand, _timeout: float | None) -> object:
        import asyncio

        running.set()
        await asyncio.to_thread(release.wait, 10)
        raise UpscaleError("enough")

    monkeypatch.setattr(agent_module, "run_upscale_async", upscale)
    Image.new("RGB", (4, 4)).save(tmp_path / "in.png")
    command = UpscaleCommand(tmp_path / "in.png", tmp_path / "out.png", scale=2)
    with running_agent(tmp_path, llama) as url:
        client = AgentClient(url)
        job = threading.Thread(target=client.run, args=(command, 30))
        job.start()
        assert running.wait(5)
        with pytest.raises(UpscaleError, match="busy"):
            client.chat("x", max_tokens=5)
        release.set()
        job.join(5)
        assert client.chat("x", max_tokens=5)[1] == 7  # the GPU was given back


def test_chat_needs_token_and_model(llama: LlamaSettings, tmp_path: Path) -> None:
    with running_agent(tmp_path, llama, token="geheim") as url:
        with pytest.raises(UpscaleError, match="AgentToken"):
            AgentClient(url).chat("x", max_tokens=5)
        assert AgentClient(url, "geheim").chat("x", max_tokens=5)[1] == 7
    with running_agent(tmp_path, None) as url:
        assert AgentClient(url).status()["captions"] is None
        with pytest.raises(UpscaleError, match="no image model"):
            AgentClient(url).chat("x", max_tokens=5)
    with pytest.raises(AgentUnreachableError):
        AgentClient("http://127.0.0.1:1").chat("x", max_tokens=5)


class LocalModel(ChatCaptioner):
    """Stands for the model on the CPU."""

    def generate(self, *_args: object, **_kwargs: object) -> str:
        return "Titel: Von der CPU"


def captioner(url: str, model: str = MODEL, retry: float = 0.0) -> tuple[AgentCaptioner, list[int]]:
    """Return a captioner on the agent at ``url`` and the loads of the local model."""
    loads: list[int] = []

    def load(settings: CaptionSettings) -> ChatCaptioner:
        loads.append(1)
        return LocalModel(settings)

    return AgentCaptioner(CaptionSettings(model=model), AgentClient(url), load, retry), loads


def test_the_captioner_uses_the_agent(llama: LlamaSettings, tmp_path: Path) -> None:
    picture = Image.new("RGB", (8, 8))
    with running_agent(tmp_path, llama) as url:
        gpu, loads = captioner(url)
        description = gpu.describe(picture).description
        assert description is not None and "|True|0.0" in description
        assert gpu.ask(picture, "Welche Tags?") == "Welche Tags?|True|0.0"
        assert gpu.rewrite("Kürze", "a, b") == "Kürze\n\na, b|False|0.0"
        assert gpu.rewrite("Kürze", "a, b", sample=True).endswith("|0.7")
        assert loads == []
        # another model than configured here: never silently the agent's
        other, loads = captioner(url, "org/other")
        assert other.describe(picture).title == "Von der CPU" and loads == [1]


def test_the_cpu_steps_in_until_the_agent_is_back(llama: LlamaSettings, tmp_path: Path) -> None:
    picture = Image.new("RGB", (8, 8))
    gpu, loads = captioner("http://127.0.0.1:1")
    assert gpu.describe(picture).title == "Von der CPU"
    assert gpu.describe(picture).title == "Von der CPU"
    assert loads == [1]  # loaded once
    with running_agent(tmp_path, llama) as url:
        gpu._agent = AgentClient(url)
        assert gpu.ask(picture, "da?") == "da?|True|0.0"
        waiting, _ = captioner("http://127.0.0.1:1", retry=60.0)
        waiting.describe(picture)
        waiting._agent = AgentClient(url)
        assert waiting.describe(picture).title == "Von der CPU"  # not asked again yet


def test_backend_setting() -> None:
    config: dict[str, Any] = {"Upscaler": {"AgentUrl": "http://pc:8010", "AgentToken": "geheim"}}
    settings = CaptionSettings.from_config(config)
    assert settings.agent == AgentClient("http://pc:8010", "geheim")
    assert "geheim" not in repr(settings)
    assert CaptionSettings.from_config({}).agent is None
    config["Captions"] = {"Backend": "Local"}
    assert CaptionSettings.from_config(config).agent is None
    config["Captions"] = {"Backend": "gpu"}
    with pytest.raises(ValueError, match="Backend"):
        CaptionSettings.from_config(config)


def test_the_status_page_names_the_image_model(llama: LlamaSettings, tmp_path: Path) -> None:
    with running_agent(tmp_path, llama) as url:
        good = agent_check(AgentClient(url), MODEL)
        assert good.level is Level.OK and good.detail.endswith("Bildmodell auf der GPU")
        other = agent_check(AgentClient(url), "org/other")
        assert other.level is Level.WARN and "org/other" in other.detail
        assert "Bildmodell" not in agent_check(AgentClient(url)).detail
    gone = dataclasses.replace(llama, weights=tmp_path / "gone.gguf")
    with running_agent(tmp_path, gone) as url:
        broken = agent_check(AgentClient(url), MODEL)
        assert broken.level is Level.WARN and "gone.gguf" in broken.detail
    with running_agent(tmp_path, None) as url:
        assert agent_check(AgentClient(url), MODEL).level is Level.OK
