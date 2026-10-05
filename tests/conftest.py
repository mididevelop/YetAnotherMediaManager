"""Suite-wide hooks."""

import os
from pathlib import Path

import pytest

E2E_DIR = Path(__file__).parent / "e2e"


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Mark browser tests ``e2e`` and run them last.

    Playwright's sync API keeps an event loop running in the main thread until the
    session ends, which would break the async tests collected after it.
    """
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
