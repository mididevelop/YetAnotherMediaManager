"""When a catalog's scheduled maintenance is due."""

from datetime import UTC, datetime, timedelta, timezone

from yamm.apps.thumbnail_viewer.maintenance_api import RETRY_AFTER, due
from yamm.shared.catalogs import Catalog
from yamm.shared.db_maintenance import maintenance_due, next_maintenance
from yamm.shared.jobs import Job, JobStatus

CET = timezone(timedelta(hours=1))
NOW = datetime(2026, 11, 16, 10, 30, tzinfo=CET)


def test_no_schedule_without_days() -> None:
    assert next_maintenance(None, 0, 3, NOW) is None
    assert not maintenance_due(None, 0, 3, NOW)


def test_never_maintained_is_due_today_from_the_hour_on() -> None:
    assert next_maintenance(None, 7, 3, NOW) == datetime(2026, 11, 16, 3, tzinfo=CET)
    assert maintenance_due(None, 7, 3, NOW)
    assert not maintenance_due(None, 7, 22, NOW)


def test_due_days_after_the_last_run_from_the_hour_on_in_local_time() -> None:
    # the last run ended at 03:20 CET, stored in UTC
    last = datetime(2026, 11, 9, 2, 20, tzinfo=UTC)
    assert next_maintenance(last, 7, 3, NOW) == datetime(2026, 11, 16, 3, tzinfo=CET)
    assert maintenance_due(last, 7, 3, NOW)
    assert not maintenance_due(last, 7, 11, NOW)
    assert not maintenance_due(last, 8, 3, NOW)


def test_a_server_that_was_off_catches_up() -> None:
    last = datetime(2026, 10, 1, 3, 0, tzinfo=CET)
    assert maintenance_due(last, 7, 3, NOW)


def _job(status: JobStatus, ended: timedelta = timedelta(0)) -> Job:
    return Job("db_maintenance", {"database": "yamm"}, status=status, finished_at=NOW - ended)


def test_due_waits_for_a_running_run_and_after_a_failure() -> None:
    catalog = Catalog("yamm", "Standard", maintenance_days=7, maintenance_hour=3)
    assert due(catalog, [], NOW)
    assert not due(catalog, [_job(JobStatus.RUNNING)], NOW)
    assert not due(catalog, [_job(JobStatus.FAILED, timedelta(hours=1))], NOW)
    assert due(catalog, [_job(JobStatus.FAILED, RETRY_AFTER)], NOW)
    assert not due(Catalog("yamm", "Standard", maintenance_days=0), [], NOW)
