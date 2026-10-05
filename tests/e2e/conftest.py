"""Browser tests: real servers + built frontends, driven by Playwright/Chromium.

Each app runs in a background thread against its own throw-away database
(``yamm_e2e``, recreated per session; override via ``YAMM_E2E_DATABASE_URL``) and
test images below ``tmp_path``. Tests are skipped when PostgreSQL is unreachable, a
frontend is not built (``npm run build``) or Chromium cannot start
(``uv run playwright install --with-deps chromium``).

Failing tests leave a screenshot in ``var/e2e/``.
"""

import asyncio
import os
import socket
import threading
import time
from collections.abc import Callable, Coroutine, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
import uvicorn
from fastapi import FastAPI
from sqlalchemy import make_url, text
from sqlalchemy.ext.asyncio import create_async_engine

from tests.integration.conftest import URL as INTEGRATION_URL
from yamm.initdb import create_schema
from yamm.shared.database import DatabaseSettings

pytest.importorskip("playwright.sync_api")

from playwright.sync_api import Browser, Error, Page, sync_playwright  # noqa: E402

SCREENSHOT_DIR = Path(__file__).resolve().parents[2] / "var" / "e2e"
E2E_URL = os.environ.get(
    "YAMM_E2E_DATABASE_URL",
    make_url(INTEGRATION_URL).set(database="yamm_e2e").render_as_string(hide_password=False),
)


def run_async[T](coro: Coroutine[object, object, T]) -> T:
    """Run ``coro`` to completion in a fresh thread.

    Playwright's sync API keeps an event loop running in the test thread, so
    ``asyncio.run`` cannot be called there directly.
    """
    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()


async def _recreate_database(url: str) -> None:
    target = make_url(url)
    admin = create_async_engine(target.set(database="postgres"), isolation_level="AUTOCOMMIT")
    try:
        async with admin.connect() as conn:
            await conn.execute(text(f'DROP DATABASE IF EXISTS "{target.database}" WITH (FORCE)'))
            await conn.execute(text(f'CREATE DATABASE "{target.database}"'))
    finally:
        await admin.dispose()
    await create_schema(DatabaseSettings(url=url))


@pytest.fixture(scope="session")
def e2e_database() -> DatabaseSettings:
    """Return settings for a freshly migrated, empty test database."""
    try:
        run_async(_recreate_database(E2E_URL))
    except OSError as exc:
        pytest.skip(f"database not reachable: {exc}")
    return DatabaseSettings(url=E2E_URL, pool_size=2)


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class LiveServer:
    """Uvicorn serving one app in a daemon thread."""

    def __init__(self, app: FastAPI) -> None:
        """Start the server and wait until it accepts requests."""
        port = _free_port()
        self.url = f"http://127.0.0.1:{port}"
        self._server = uvicorn.Server(
            uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
        )
        self._thread = threading.Thread(target=self._server.run, daemon=True)
        self._thread.start()
        deadline = time.monotonic() + 15
        while not self._server.started:
            if not self._thread.is_alive() or time.monotonic() > deadline:
                raise RuntimeError("test server did not start")
            time.sleep(0.05)

    def stop(self) -> None:
        """Shut the server down (runs the app's lifespan shutdown)."""
        self._server.should_exit = True
        self._thread.join(timeout=10)


@pytest.fixture(scope="session")
def live_server() -> Iterator[Callable[[FastAPI], LiveServer]]:
    """Return a factory starting apps; all of them stop at session end."""
    servers: list[LiveServer] = []

    def start(app: FastAPI) -> LiveServer:
        server = LiveServer(app)
        servers.append(server)
        return server

    yield start
    for server in servers:
        server.stop()


def require_frontend(dist: Path) -> None:
    """Skip unless the React app at ``dist`` has been built."""
    if not (dist / "index.html").is_file():
        pytest.skip(f"frontend not built: {dist} (run `npm run build`)")


@pytest.fixture(scope="session")
def browser() -> Iterator[Browser]:
    """Launch headless Chromium once per session."""
    with sync_playwright() as pw:
        try:
            chromium = pw.chromium.launch()
        except Error as exc:
            pytest.skip(f"Chromium not usable: {str(exc).splitlines()[0]}")
        yield chromium
        chromium.close()


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo) -> Iterator[None]:
    """Expose the call outcome to fixtures as ``item.rep_call``."""
    report = yield
    if report.when == "call":
        item.rep_call = report  # type: ignore[attr-defined]
    return report


@pytest.fixture
def page(browser: Browser, request: pytest.FixtureRequest) -> Iterator[Page]:
    """Yield a fresh page (own context, so no shared ``localStorage``)."""
    context = browser.new_context(viewport={"width": 1400, "height": 900}, locale="de-DE")
    context.set_default_timeout(10_000)
    pg = context.new_page()
    errors: list[str] = []
    pg.on("pageerror", lambda exc: errors.append(str(exc)))
    yield pg
    report = getattr(request.node, "rep_call", None)
    if report is not None and report.failed:
        SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
        pg.screenshot(path=SCREENSHOT_DIR / f"{request.node.name}.png", full_page=True)
    context.close()
    assert not errors, f"JavaScript errors: {errors}"
