"""Health of the installation in one place (``/api/status``).

``/api/health`` stays the plain liveness probe of the container. This page answers "is
everything that YAMM depends on in order?": the database, the newest backup, the catalog's
last database maintenance, the upscale agent, the job queues, the watched folders, the
free space of the cache, trash and backup folders, the catalog files the last check found
missing or damaged, size and age of the trash, the tags without images (only a hint), and
the size of the catalogs and of this catalog's tables (as ``yamm-db status`` shows them).
Each check returns a level (``ok``, ``warn``, ``error`` or ``off`` for something not
configured); the overall level is the worst one.
"""

import asyncio
import shutil
import time
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from enum import IntEnum, StrEnum
from pathlib import Path
from typing import Any

from fastapi import APIRouter
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from yamm import __version__
from yamm.apps.thumbnail_viewer import backup_api, maintenance_api, trash_api
from yamm.apps.thumbnail_viewer.catalog import unused_tags
from yamm.apps.thumbnail_viewer.deps import AppState, SessionDep, StateDep
from yamm.apps.thumbnail_viewer.models import (
    DAMAGE_TRUNCATED,
    DAMAGE_UNREADABLE,
    CatalogImage,
    CatalogTag,
    CatalogWatchFolder,
)
from yamm.apps.thumbnail_viewer.schemas import (
    CatalogSizeOut,
    CheckOut,
    StatusOut,
    StorageOut,
    TableSizeOut,
)
from yamm.apps.thumbnail_viewer.watch import list_watch_folders
from yamm.apps.upscaler.remote import AgentClient
from yamm.apps.upscaler.runner import UpscaleError
from yamm.backup import BackupFile, BackupOptions, database_of
from yamm.initdb import SchemaAge, schema_age
from yamm.shared.catalog_profile import Feature, has_feature
from yamm.shared.catalogs import Catalog
from yamm.shared.db_maintenance import (
    TableStatus,
    database_sizes,
    next_maintenance,
    table_sizes,
)
from yamm.shared.jobs import ACTIVE, Job, JobStatus
from yamm.shared.raw import RAW_MISSING, libraw_version
from yamm.shared.trash import TrashDay, TrashOptions, list_days

router = APIRouter(prefix="/api/status", tags=["status"])

GIB = 1024**3
#: free space below this is an error / a warning (or below ``LOW_FRACTION`` of the disk)
CRITICAL_FREE = 1 * GIB
LOW_FREE = 5 * GIB
LOW_FRACTION = 0.05
#: failed jobs younger than this are reported
FAILED_WITHIN = timedelta(hours=24)
#: a database answer slower than this is a warning (seconds)
SLOW_DATABASE = 1.0
#: names of unused tags shown on the status page (``yamm-catalog-audit`` lists more)
UNUSED_TAGS_SHOWN = 10


class Level(StrEnum):
    """Result of one check."""

    OK = "ok"
    WARN = "warn"
    ERROR = "error"
    OFF = "off"


class _Rank(IntEnum):
    OFF = 0
    OK = 1
    WARN = 2
    ERROR = 3


@dataclass(frozen=True, slots=True)
class Check:
    """One line of the status page."""

    key: str
    label: str
    level: Level
    detail: str


def worst(checks: Sequence[Check]) -> Level:
    """Return the worst level of ``checks`` (``off`` does not count; no checks: ``ok``)."""
    rank = max((_Rank[c.level.name] for c in checks), default=_Rank.OK)
    return Level(rank.name.lower()) if rank > _Rank.OFF else Level.OK


def format_bytes(size: float) -> str:
    """Return ``size`` as "12,3 GB" (powers of 1024)."""
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024:
            return f"{value:.1f} {unit}".replace(".", ",") if unit != "B" else f"{value:.0f} B"
        value /= 1024
    return f"{value:.1f} TB".replace(".", ",")


def disk_check(key: str, label: str, folder: Path) -> Check:
    """Report the free space of the disk holding ``folder`` (or its nearest existing parent)."""
    path = folder
    while not path.exists() and path != path.parent:
        path = path.parent
    try:
        usage = shutil.disk_usage(path)
    except OSError as exc:
        return Check(key, label, Level.ERROR, f"{folder}: {exc}")
    detail = f"{format_bytes(usage.free)} frei von {format_bytes(usage.total)} ({folder})"
    if not folder.exists():
        detail += ", Ordner wird bei Bedarf angelegt"
    if usage.free < CRITICAL_FREE:
        return Check(key, label, Level.ERROR, detail)
    if usage.free < LOW_FREE or usage.free < usage.total * LOW_FRACTION:
        return Check(key, label, Level.WARN, detail)
    return Check(key, label, Level.OK, detail)


def backup_check(
    options: BackupOptions, backups: Sequence[BackupFile], last: Job | None, now: datetime
) -> Check:
    """Report age and test state of the newest backup and a failed last backup."""
    label = "Datenbank-Sicherung"
    newest = backups[0] if backups else None
    if last is not None and last.status == JobStatus.FAILED:
        return Check("backup", label, Level.ERROR, f"Letzte Sicherung fehlgeschlagen: {last.error}")
    if newest is None:
        level = Level.WARN if options.interval_hours else Level.OFF
        return Check("backup", label, level, f"Keine Sicherung in {options.directory}")
    age = now - newest.created
    days = age / timedelta(days=1)
    detail = (
        f"Neueste vor {days:.1f} Tagen" if days >= 1 else f"Neueste vor {age.seconds // 3600} h"
    )
    verified = newest.info.verified if newest.info else None
    detail += {
        "restore": ", testweise wiederhergestellt",
        "list": ", gelesen (noch nicht testweise wiederhergestellt)",
    }.get(verified or "", ", nicht geprüft")
    if options.interval_hours == 0:
        return Check("backup", label, Level.OFF, f"{detail} (keine automatische Sicherung)")
    if age > 2 * timedelta(hours=options.interval_hours):
        return Check("backup", label, Level.WARN, f"{detail}: überfällig")
    return Check("backup", label, Level.OK, detail)


def maintenance_check(
    catalog: Catalog, last: Job | None, now: datetime, *, scheduled: bool
) -> Check:
    """Report the catalog's last maintenance run, a failed run and an overdue one."""
    label = "Datenbank-Wartung"
    if last is not None and last.status == JobStatus.FAILED:
        return Check(
            "maintenance", label, Level.WARN, f"Letzte Wartung fehlgeschlagen: {last.error}"
        )
    if last is not None and last.status in ACTIVE:
        return Check("maintenance", label, Level.OK, "Wartung läuft")
    done = catalog.maintenance_at
    if done is None:
        detail = "Noch nie gewartet"
    else:
        age = now - done
        days = age / timedelta(days=1)
        detail = (
            f"Zuletzt vor {days:.1f} Tagen" if days >= 1 else f"Zuletzt vor {age.seconds // 3600} h"
        )
        result = catalog.maintenance_result or {}
        if pruned := result.get("pruned_embeddings"):
            detail += f", {pruned} verwaiste Embeddings gelöscht"
        if forgotten := result.get("pruned_removed_files"):
            detail += f", {forgotten} Einträge verschwundener Dateien vergessen"
    if not scheduled or catalog.maintenance_days <= 0:
        return Check("maintenance", label, Level.OFF, f"{detail} (nicht geplant)")
    due = next_maintenance(done, catalog.maintenance_days, catalog.maintenance_hour, now)
    if due is not None and now - due > timedelta(days=1):
        return Check("maintenance", label, Level.WARN, f"{detail}: überfällig")
    if due is not None:
        detail += f", nächste ab {due:%d.%m. %H:%M}"
    return Check("maintenance", label, Level.OK, detail)


def trash_check(
    days: Sequence[TrashDay], options: TrashOptions, last: Job | None, today: date
) -> Check:
    """Report size and age of the trash and whether it is emptied by itself."""
    label = "Papierkorb"
    if last is not None and last.status == JobStatus.FAILED:
        return Check("trash", label, Level.WARN, f"Leeren fehlgeschlagen: {last.error}")
    rule = (
        f"nach {options.keep_days} Tagen endgültig gelöscht"
        if options.auto
        else "nicht automatisch geleert"
    )
    if not days:
        return Check("trash", label, Level.OK, f"Leer ({rule})")
    size, files = sum(d.size for d in days), sum(d.files for d in days)
    oldest = max(d.age(today) for d in days)
    detail = f"{format_bytes(size)} in {files} Dateien, älteste seit {oldest} Tagen ({rule})"
    return Check("trash", label, Level.OK, detail)


def caption_model_note(answer: dict[str, Any], model: str) -> tuple[bool, str]:
    """Return whether the agent's image model is fine, and what to say about it.

    Nothing to say when none is set up there: the captioner then uses the CPU.
    """
    if not (captions := answer.get("captions")):
        return True, ""
    if not captions.get("available"):
        return False, f"; Bildmodell auf der CPU: {captions.get('reason')}"
    if captions.get("model") != model:
        other = captions.get("model")
        return False, f"; Bildmodell auf der CPU: der Agent hat {other}, eingestellt ist {model}"
    return True, "; Bildmodell auf der GPU"


def agent_check(agent: AgentClient | None, caption_model: str | None = None) -> Check:
    """Ask the upscale agent whether it can upscale (blocking: HTTP).

    ``caption_model``: the captioner's model if it may run on the agent (``None``: not).
    """
    label = "Upscale-Agent"
    if agent is None:
        return Check("agent", label, Level.OFF, "Nicht eingerichtet (<Upscaler> AgentUrl)")
    url = agent.url
    try:
        answer = agent.status()
    except UpscaleError as exc:
        return Check("agent", label, Level.ERROR, str(exc))
    if not answer.get("available"):
        return Check("agent", label, Level.WARN, f"{url}: {answer.get('reason') or 'nicht bereit'}")
    fine, note = caption_model_note(answer, caption_model) if caption_model else (True, "")
    return Check(
        "agent",
        label,
        Level.OK if fine else Level.WARN,
        f"{url} bereit, Modell {answer.get('model')}{note}",
    )


def jobs_check(jobs: Sequence[Job], now: datetime) -> Check:
    """Report running jobs and jobs that failed within the last day."""
    label = "Hintergrundjobs"
    running = [j for j in jobs if j.status in ACTIVE]
    failed = [
        j
        for j in jobs
        if j.status == JobStatus.FAILED and now - (j.finished_at or j.created_at) < FAILED_WITHIN
    ]
    parts = [f"{len(running)} aktiv"]
    if running:
        parts[0] += " (" + ", ".join(sorted({j.kind for j in running})) + ")"
    if failed:
        kinds = ", ".join(sorted({j.kind for j in failed}))
        parts.append(f"{len(failed)} in 24 h fehlgeschlagen ({kinds})")
        return Check("jobs", label, Level.WARN, "; ".join(parts))
    return Check("jobs", label, Level.OK, "; ".join(parts))


def watch_check(folders: Sequence[CatalogWatchFolder], minutes: int) -> Check:
    """Report watched folders whose last check failed."""
    label = "Überwachte Ordner"
    if not folders:
        return Check("watch", label, Level.OFF, "Keine überwachten Ordner")
    broken = [f for f in folders if f.error]
    every = f"alle {minutes} min" if minutes else "nur auf Anfrage"
    if broken:
        first = broken[0]
        return Check(
            "watch",
            label,
            Level.WARN,
            f"{len(broken)} von {len(folders)} mit Fehler: {first.path}: {first.error}",
        )
    return Check("watch", label, Level.OK, f"{len(folders)} Ordner, geprüft {every}")


def raw_check(catalog: Catalog) -> Check | None:
    """Report whether RAW files can be read; ``None`` for catalog types without RAW."""
    if not has_feature(catalog, Feature.RAW):
        return None
    label = "RAW-Dateien"
    if (version := libraw_version()) is None:
        return Check(
            "raw", label, Level.WARN, f"werden nicht importiert, Extra fehlt: {RAW_MISSING}"
        )
    return Check("raw", label, Level.OK, f"werden gelesen (LibRaw {version})")


async def database_check(state: AppState, session: AsyncSession) -> Check:
    """Time a trivial query and compare the schema revision with this YAMM's migrations."""
    label = "Datenbank"
    name = database_of(state.database)
    start = time.perf_counter()
    try:
        await session.execute(text("SELECT 1"))
        revision = await session.scalar(text("SELECT version_num FROM alembic_version"))
    except Exception as exc:
        return Check("database", label, Level.ERROR, f"{name}: {type(exc).__name__}: {exc}")
    seconds = time.perf_counter() - start
    detail = f"{name}, Antwort in {seconds * 1000:.0f} ms, Schema {revision}"
    if revision and schema_age(revision) is SchemaAge.NEWER:
        return Check("database", label, Level.ERROR, f"{detail} (neuer als dieses YAMM)")
    if seconds > SLOW_DATABASE:
        return Check("database", label, Level.WARN, f"{detail}: langsam")
    return Check("database", label, Level.OK, detail)


async def files_check(session: AsyncSession) -> Check:
    """Count catalog images whose file is missing or damaged (as the last file check found)."""
    label = "Bilddateien"
    missing, truncated, unreadable, total = (
        await session.execute(
            select(
                func.count().filter(CatalogImage.missing),
                func.count().filter(CatalogImage.file_damage == DAMAGE_TRUNCATED),
                func.count().filter(CatalogImage.file_damage == DAMAGE_UNREADABLE),
                func.count(),
            )
        )
    ).one()
    detail = f"{total} Bilder"
    problems = [
        f"{count} {what}"
        for count, what in (
            (missing, "fehlen"),
            (unreadable, "unlesbar"),
            (truncated, "abgeschnitten"),
        )
        if count
    ]
    if problems:
        return Check(
            "files", label, Level.WARN, f"{detail}, {', '.join(problems)} (Katalog prüfen)"
        )
    return Check("files", label, Level.OK, detail)


async def tags_check(session: AsyncSession) -> Check:
    """Count the tags and name those without images (a hint, never a warning)."""
    label = "Tags"
    total = await session.scalar(select(func.count(CatalogTag.id))) or 0
    unused = await unused_tags(session)
    detail = f"{total} Tags"
    if unused:
        names = ", ".join(unused[:UNUSED_TAGS_SHOWN])
        if (more := len(unused) - UNUSED_TAGS_SHOWN) > 0:
            names += f" und {more} weitere"
        detail += f", {len(unused)} ohne Bilder: {names}"
    return Check("tags", label, Level.OK, detail)


@dataclass(frozen=True, slots=True)
class CatalogSize:
    """Size of one catalog's database."""

    database: str
    name: str
    bytes: int
    active: bool


@dataclass(frozen=True, slots=True)
class Storage:
    """Sizes of the catalogs and of the active catalog's tables (largest first)."""

    catalogs: list[CatalogSize]
    tables: list[TableStatus]


async def read_storage(state: AppState, session: AsyncSession) -> Storage:
    """Read the size of every catalog and of the active catalog's tables."""
    listed = await state.catalogs.list_catalogs() if state.catalogs else [state.catalog]
    if all(c.database != state.catalog.database for c in listed):
        listed = [state.catalog, *listed]
    sizes = await database_sizes(session, [c.database for c in listed])
    catalogs = [
        CatalogSize(c.database, c.name, sizes[c.database], c.database == state.catalog.database)
        for c in listed
        if c.database in sizes
    ]
    return Storage(catalogs, await table_sizes(session))


def size_check(storage: Storage | None, error: str | None = None) -> Check:
    """Summarise the sizes: this catalog, all catalogs together and the largest table."""
    label = "Datenbank-Größe"
    if storage is None:
        return Check("size", label, Level.WARN, f"Nicht lesbar: {error}")
    active = next((c for c in storage.catalogs if c.active), None)
    parts = [f"Dieser Katalog {format_bytes(active.bytes)}" if active else "Katalog unbekannt"]
    if len(storage.catalogs) > 1:
        total = sum(c.bytes for c in storage.catalogs)
        parts.append(f"alle {len(storage.catalogs)} Kataloge {format_bytes(total)}")
    if storage.tables:
        largest = storage.tables[0]
        parts.append(f"größte Tabelle {largest.name} ({format_bytes(largest.total_bytes)})")
    return Check("size", label, Level.OK, ", ".join(parts))


def storage_out(storage: Storage) -> StorageOut:
    """Return ``storage`` as the API shows it."""
    return StorageOut(
        catalogs=[
            CatalogSizeOut(database=c.database, name=c.name, bytes=c.bytes, active=c.active)
            for c in storage.catalogs
        ],
        tables=[
            TableSizeOut(
                name=t.name,
                total_bytes=t.total_bytes,
                index_bytes=t.index_bytes,
                rows=t.live_rows,
            )
            for t in storage.tables
        ],
    )


async def collect(state: AppState, session: AsyncSession) -> tuple[list[Check], Storage | None]:
    """Run all checks (the blocking ones in threads); also return the sizes read."""
    settings = state.settings
    options = settings.backup.options()
    now = datetime.now(UTC)
    backups, agent, trash_days = await asyncio.gather(
        asyncio.to_thread(backup_api.list_backups, options.directory, database_of(state.database)),
        asyncio.to_thread(
            agent_check,
            settings.upscaler.agent,
            settings.captions.model if settings.captions.agent is not None else None,
        ),
        asyncio.to_thread(list_days, settings.trash_dir),
    )
    jobs = [j for runner in state.context.runners for j in runner.list()]
    last_backup = backup_api.last_job(state)
    maintenance = next(
        (
            j
            for j in state.maintenance_jobs.list()
            if j.params.get("database") == state.catalog.database
        ),
        None,
    )
    storage: Storage | None = None
    storage_error: str | None = None
    try:
        storage = await read_storage(state, session)
    except Exception as exc:  # noqa: BLE001 - a status page reports, it does not fail
        await session.rollback()
        storage_error = f"{type(exc).__name__}: {exc}"
    checks = [
        await database_check(state, session),
        backup_check(options, backups, last_backup, now),
        maintenance_check(
            state.catalog,
            maintenance,
            maintenance_api.local_now(),
            scheduled=settings.maintenance,
        ),
        size_check(storage, storage_error),
        agent,
        jobs_check(jobs, now),
        watch_check(await list_watch_folders(session), settings.watch_minutes),
        await files_check(session),
        await tags_check(session),
        trash_check(
            trash_days,
            settings.trash.options(),
            next(iter(trash_api.trash_jobs(state)), None),
            date.today(),
        ),
        disk_check("disk_cache", "Platz: Vorschaubilder", settings.cache_dir),
        disk_check("disk_trash", "Platz: Papierkorb", settings.trash_dir),
        disk_check("disk_backup", "Platz: Sicherungen", options.directory),
    ]
    if (raw := raw_check(state.catalog)) is not None:
        checks.insert(checks.index(agent) + 1, raw)
    return checks, storage


@router.get("")
async def status(state: StateDep, session: SessionDep) -> StatusOut:
    """Return the checks of this installation and the worst level among them."""
    checks, storage = await collect(state, session)
    return StatusOut(
        version=__version__,
        catalog=state.catalog.name,
        level=worst(checks).value,
        checked_at=datetime.now(UTC),
        checks=[
            CheckOut(key=c.key, label=c.label, level=c.level.value, detail=c.detail) for c in checks
        ],
        storage=storage_out(storage) if storage else None,
    )
