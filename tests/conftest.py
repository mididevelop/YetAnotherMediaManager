"""Suite-wide hooks."""

import os
import warnings
from collections.abc import Iterator
from functools import partialmethod
from pathlib import Path

import pytest
from sqlalchemy import make_url
from sqlalchemy.exc import SQLAlchemyError

import yamm.shared.database
from tests.db import DISPOSABLE_SUFFIXES, disposable_databases, drop_databases, run_async
from yamm.shared.jobs import JobRunner

E2E_DIR = Path(__file__).parent / "e2e"
#: seconds a test waits for the background jobs of a runner before it fails
WAIT_IDLE_TIMEOUT = 120.0


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Mark browser tests ``e2e`` and run them last; drop ``clip_model`` tests by default.

    Playwright's sync API keeps an event loop running in the main thread until the
    session ends, which would break the async tests collected after it. Tests of the
    real SigLIP model need the ``clip`` extra and its weights: they are deselected (not
    skipped, which fails CI) unless ``YAMM_CLIP_MODEL=1``. Tests of real RAW files
    (``raw_samples``) are deselected while there are no sample files.
    """
    dropped = []
    if os.environ.get("YAMM_CLIP_MODEL") != "1":
        dropped += [item for item in items if item.get_closest_marker("clip_model")]
    dropped += [
        item
        for item in items
        if item.get_closest_marker("raw_samples")
        and not getattr(getattr(item, "module", None), "FILES", None)
    ]
    if dropped:
        config.hook.pytest_deselected(items=dropped)
        items[:] = [item for item in items if item not in dropped]
    for item in items:
        if item.path.is_relative_to(E2E_DIR):
            item.add_marker(pytest.mark.e2e)
    items.sort(key=lambda item: item.path.is_relative_to(E2E_DIR))


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo) -> pytest.TestReport:
    """With ``YAMM_NO_SKIP=1`` (CI) a skipped test fails: missing services must not pass."""
    report: pytest.TestReport = yield
    if report.skipped and os.environ.get("YAMM_NO_SKIP") == "1":
        report.outcome = "failed"
        report.longrepr = f"skipped although YAMM_NO_SKIP=1: {report.longrepr}"
    return report


@pytest.fixture(autouse=True, scope="session")
def _jobs_never_hang_a_test() -> Iterator[None]:
    """Give every ``JobRunner.wait_idle`` of the tests a timeout.

    A job that never ends then fails its test with the jobs still active and where they
    wait, instead of holding the run until the CI job is cancelled.
    """
    with pytest.MonkeyPatch.context() as patch:
        timed = partialmethod(JobRunner.wait_idle, timeout=WAIT_IDLE_TIMEOUT)
        patch.setattr(JobRunner, "wait_idle", timed)
        yield


@pytest.fixture(autouse=True, scope="session")
def _drop_test_databases() -> Iterator[None]:
    """Drop the test databases this run created, once it ends.

    Databases with a disposable suffix that did not exist at the start are dropped (the
    ones of ``recreate_database`` as well as catalogs the apps under test create). Set
    ``YAMM_KEEP_TEST_DATABASES=1`` to keep them for a look after a failure. Without a
    reachable server there is nothing to clean up.
    """
    url = os.environ.get("YAMM_TEST_DATABASE_URL", yamm.shared.database.DatabaseSettings().url)
    try:
        before = run_async(disposable_databases(url))
    except OSError, SQLAlchemyError:
        before = None
    yield
    if before is None or os.environ.get("YAMM_KEEP_TEST_DATABASES") == "1":
        return
    try:
        run_async(drop_databases(url, run_async(disposable_databases(url)) - before))
    except (OSError, SQLAlchemyError) as error:
        warnings.warn(f"test databases not dropped: {error}", stacklevel=1)


@pytest.fixture(autouse=True, scope="session")
def _only_disposable_databases() -> Iterator[None]:
    """Fail any test that would open a YAMM engine on a real database (e.g. ``yamm``).

    All engines are created by :func:`yamm.shared.database.create_engine`; an app built
    without ``database=`` would silently fall back to the production URL.
    """
    original = yamm.shared.database.create_async_engine

    def guarded(url: object, **kwargs: object) -> object:
        name = make_url(str(url)).database or ""
        if not name.endswith(DISPOSABLE_SUFFIXES):
            raise AssertionError(f"test tried to use database {name!r}; pass a test database")
        return original(url, **kwargs)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(yamm.shared.database, "create_async_engine", guarded)
        yield
