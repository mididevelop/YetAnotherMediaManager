"""Upscaling through the upscale agent, as the YAMM container does it (fake binary)."""

import asyncio
import socket
import threading
import time
from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager
from pathlib import Path

import httpx2
import pytest
import uvicorn
from PIL import Image
from sqlalchemy.ext.asyncio import AsyncSession

from tests.fakes import write_fake_upscayl, write_fake_video2x
from tests.video import make_video
from yamm.apps.thumbnail_viewer.api import create_app, get_session
from yamm.apps.thumbnail_viewer.darktable_import import DarktableData
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.apps.upscaler import UpscaleCommand, UpscaleError, UpscalerSettings
from yamm.apps.upscaler.agent import create_app as create_agent
from yamm.apps.upscaler.remote import AgentClient
from yamm.shared.database import DatabaseSettings

from .catalog_data import load_catalog
from .test_catalog import _img


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@contextmanager
def running_agent(tmp_path: Path, token: str | None = None) -> Iterator[str]:
    """A running agent with the fake binary and two models (its own settings)."""
    models = tmp_path / "models"
    models.mkdir(exist_ok=True)
    for name in ("upscayl-standard-4x", "fast"):
        (models / f"{name}.param").touch()
    settings = UpscalerSettings(
        section={
            "Binary": str(write_fake_upscayl(tmp_path)),
            "ModelsDir": str(models),
            "Video2xBinary": str(write_fake_video2x(tmp_path)),
        },
        agent_token=token,
    )
    port = _free_port()
    server = uvicorn.Server(
        uvicorn.Config(create_agent(settings), host="127.0.0.1", port=port, log_level="warning")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(200):
        if server.started:
            break
        time.sleep(0.02)
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        thread.join(5)


@pytest.fixture
def agent_url(tmp_path: Path) -> Iterator[str]:
    with running_agent(tmp_path) as url:
        yield url


def test_agent_runs_commands(agent_url: str, tmp_path: Path) -> None:
    client = AgentClient(agent_url)
    status = client.status()
    assert status["available"] is True and status["models"] == ["fast", "upscayl-standard-4x"]

    Image.new("RGB", (20, 10)).save(tmp_path / "in.png")
    # the client's binary is ignored: the agent uses its own
    command = UpscaleCommand(
        tmp_path / "in.png", tmp_path / "out" / "in_x2.png", binary=Path("C:/nope.exe"), scale=2
    )
    result = client.run(command, timeout=30)
    assert result.ok and Image.open(command.output_path).size == (40, 20)
    # the result came back over HTTP: nothing else was written next to it
    assert [p.name for p in (tmp_path / "out").iterdir()] == ["in_x2.png"]

    Image.new("RGB", (5, 5)).save(tmp_path / "broken.png")
    failed = client.run(command.with_paths(tmp_path / "broken.png", tmp_path / "b.png"), None)
    assert not failed.ok and "decode image failed" in failed.stderr
    assert not (tmp_path / "b.png").exists() and not (tmp_path / "b.png.part").exists()

    with pytest.raises(UpscaleError, match="input does not exist"):
        client.run(command.with_paths(tmp_path / "missing.png", tmp_path / "m.png"), None)
    with pytest.raises(UpscaleError, match="not reachable"):
        AgentClient("http://127.0.0.1:1").status()


def test_agent_requires_its_token(tmp_path: Path) -> None:
    Image.new("RGB", (4, 4)).save(tmp_path / "in.png")
    command = UpscaleCommand(tmp_path / "in.png", tmp_path / "out.png", scale=2)
    with running_agent(tmp_path, token="geheim") as url:
        for wrong in (None, "falsch"):
            with pytest.raises(UpscaleError, match="AgentToken"):
                AgentClient(url, wrong).status()
            with pytest.raises(UpscaleError, match="AgentToken"):
                AgentClient(url, wrong).run(command, 30)
        assert AgentClient(url, "geheim").run(command, 30).ok


def test_agent_rejects_odd_models(agent_url: str, tmp_path: Path) -> None:
    Image.new("RGB", (4, 4)).save(tmp_path / "in.png")
    command = UpscaleCommand(tmp_path / "in.png", tmp_path / "out.png", model="../x", scale=2)
    with pytest.raises(UpscaleError, match="invalid request"):
        AgentClient(agent_url).run(command, 30)


@pytest.fixture
async def client(
    session: AsyncSession, tmp_path: Path, test_database: DatabaseSettings, agent_url: str
) -> AsyncIterator[httpx2.AsyncClient]:
    pics = tmp_path / "pics"
    pics.mkdir()
    Image.new("RGB", (40, 30), "red").save(pics / "img1.jpg")
    await load_catalog(session, DarktableData([_img(1, str(pics))], [], []))
    app = create_app(
        ThumbnailViewerSettings(
            database=test_database,
            roots=(pics,),
            cache_dir=tmp_path / "cache",
            trash_dir=tmp_path / "trash",
            # like the container: no usable binary here, everything runs on the agent
            upscaler=UpscalerSettings(
                section={"Binary": "/mnt/c/missing/upscayl-bin.exe"},
                output_dir=tmp_path / "upscaled",
                agent_url=agent_url,
            ),
        )
    )

    async def same_session() -> AsyncIterator[AsyncSession]:
        yield session

    app.dependency_overrides[get_session] = same_session
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://test") as c:
        c.out = tmp_path / "upscaled"  # type: ignore[attr-defined]
        c.pics = pics  # type: ignore[attr-defined]
        c.app = app  # type: ignore[attr-defined]
        yield c


async def test_thumbnail_viewer_upscales_on_the_agent(client: httpx2.AsyncClient) -> None:
    options = (await client.get("/api/upscale/options")).json()
    assert options["available"] is True and options["models"] == ["fast", "upscayl-standard-4x"]

    ids = [i["id"] for i in (await client.get("/api/catalog/images")).json()["images"]]
    started = await client.post("/api/upscale", json={"image_ids": ids, "scale": 2})
    assert started.status_code == 202, started.text
    for _ in range(300):
        job = (await client.get(f"/api/upscale/{started.json()['id']}")).json()
        if job["status"] in {"done", "failed"}:
            break
        await asyncio.sleep(0.02)
    assert (job["status"], job["done"]) == ("done", 1), job
    pics: Path = client.pics  # type: ignore[attr-defined]
    # a catalog image: written by the agent next to its original, in its format
    assert sorted(p.name for p in pics.iterdir()) == ["img1.jpg", "img1_x2.jpg"]


async def test_options_when_the_agent_is_down(tmp_path: Path) -> None:
    app = create_app(
        ThumbnailViewerSettings(
            database=DatabaseSettings(url="postgresql+asyncpg://u@localhost/unused_test"),
            cache_dir=tmp_path / "cache",
            upscaler=UpscalerSettings(output_dir=tmp_path / "up", agent_url="http://127.0.0.1:1"),
        )
    )
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://test") as c:
        options = (await c.get("/api/upscale/options")).json()
    assert options["available"] is False
    assert "not reachable" in options["reason"] and "yamm-upscale-agent" in options["reason"]


def test_agent_upscales_videos(agent_url: str, tmp_path: Path) -> None:
    pytest.importorskip("av")
    from yamm.shared.video import probe

    client = AgentClient(agent_url)
    video = client.status()["video"]
    assert video == {"available": True, "reason": None, "model": "realesr-animevideov3"}

    make_video(tmp_path / "clip.mp4", seconds=1, size=(32, 18))
    progress: list[float] = []
    out = tmp_path / "out" / "clip.mkv"
    client.upscale_video(tmp_path / "clip.mp4", out, 4, progress.append, threading.Event(), 0.05)
    meta = probe(out)
    assert (meta.width, meta.height) == (128, 72)
    assert progress and progress[-1] == 1.0
    assert [p.name for p in out.parent.iterdir()] == ["clip.mkv"]  # no .part left

    make_video(tmp_path / "broken.mp4", seconds=1, size=(32, 18))
    with pytest.raises(UpscaleError, match="Could not open input"):
        client.upscale_video(
            tmp_path / "broken.mp4", tmp_path / "b.mkv", 2, lambda _f: None, threading.Event(), 0.05
        )
    assert not (tmp_path / "b.mkv").exists()


def test_cancelling_a_video_on_the_agent(agent_url: str, tmp_path: Path) -> None:
    pytest.importorskip("av")
    client = AgentClient(agent_url)
    make_video(tmp_path / "slow.mp4", seconds=1, size=(32, 18))
    cancelled = threading.Event()
    with pytest.raises(UpscaleError, match="cancelled"):
        client.upscale_video(
            tmp_path / "slow.mp4",
            tmp_path / "s.mkv",
            2,
            lambda f: f > 0 and cancelled.set(),
            cancelled,
            0.05,
        )
    assert not (tmp_path / "s.mkv").exists()
    task = client.submit_video(tmp_path / "slow.mp4", 2)
    client.cancel_video(task)
    for _ in range(100):  # the agent forgets it once video2x has stopped
        try:
            client.video_state(task)
        except UpscaleError as exc:
            assert "404" in str(exc)
            break
        time.sleep(0.05)
    else:
        raise AssertionError("the cancelled task was not forgotten")
