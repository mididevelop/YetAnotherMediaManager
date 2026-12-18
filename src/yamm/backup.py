"""Database backups with ``pg_dump`` / ``pg_restore`` (``yamm-backup``, ``yamm-restore``).

The PostgreSQL client tools run inside the database container (``docker exec``, the
``pgvector/pgvector`` image ships them), so nothing has to be installed next to YAMM; the
archive is streamed into the backup folder on this machine. Without a container the local
binaries are used. Backups are ``pg_dump`` custom-format archives (compressed), named
after the catalog's database (``yamm-YYYY-MM-DD_HHMMSS.dump``, ``yamm_privat-….dump``);
the oldest beyond ``keep`` are deleted per catalog.

Next to each archive a small JSON file (``….dump.json``) names the YAMM version that wrote
it and the schema revision (Alembic) it holds, so ``yamm-restore`` refuses a backup made
by a newer YAMM (whose schema this version does not know) and migrates an older one.

A backup counts only if it can be read back: each new archive is listed with
``pg_restore --list`` right after the dump (unreadable ones are deleted and the backup
fails), and :func:`verify_restore` restores one into a scratch database, compares the
schema revision and counts the images (``yamm-restore --verify``, the "Prüfen" button of
the UI). The result is stored next to the archive.

The thumbnail viewer runs them on a schedule; the folder, the number kept, the interval
and whether the embeddings (CNN, semantic search) are included can be changed in its UI
(stored in a small JSON state file, so restoring an old backup does not change them).
"""

import argparse
import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Self

from sqlalchemy import make_url

from yamm.shared.cli import friendly_errors
from yamm.shared.config import PROJECT_ROOT, config_path, load_config, resolve_path
from yamm.shared.database import DatabaseSettings
from yamm.shared.logging import configure_logging, get_logger

log = get_logger(__name__)

DEFAULT_DIR = Path("var/backups")
DEFAULT_STATE_FILE = Path("var/backup.json")
DEFAULT_CONTAINER = "yamm-postgres"
SUFFIX = ".dump"
#: appended to the archive name for its :class:`BackupInfo`
INFO_SUFFIX = ".json"
#: ``<database>-YYYY-MM-DD_HHMMSS.dump``
ARCHIVE_RE = re.compile(r"(?P<database>[a-z0-9_]+)-\d{4}-\d{2}-\d{2}_\d{6}\.dump")
#: table of the duplicate finder's CNN embeddings (kept by ``yamm-reset``)
EMBEDDINGS_TABLE = "image_embeddings"
#: tables whose data ``--no-embeddings`` leaves out (recomputable, but slow on a CPU):
#: the CNN embeddings and the semantic search's SigLIP embeddings of images, prompts,
#: prompt phrases and prompts with the alternatives shown
EMBEDDING_TABLES = (
    EMBEDDINGS_TABLE,
    "image_clip_embeddings",
    "prompt_clip_embeddings",
    "prompt_phrase_embeddings",
    "prompt_variant_embeddings",
)
#: appended to the catalog's database for the scratch database of :func:`verify_restore`
#: (``_test`` keeps it out of the list of catalogs)
VERIFY_SUFFIX = "_verify_test"
#: ``BackupInfo.verified``: the archive is readable / was restored into a scratch database
VERIFIED_LIST = "list"
VERIFIED_RESTORE = "restore"
#: docker CLIs tried in this order (``docker.exe``: Docker Desktop from WSL)
DOCKER_CANDIDATES = ("docker", "docker.exe")


class BackupError(RuntimeError):
    """``pg_dump`` / ``pg_restore`` failed or is not available."""


@dataclass(frozen=True, slots=True)
class BackupOptions:
    """What the UI may change: folder, number of backups kept, interval, embeddings."""

    directory: Path = PROJECT_ROOT / DEFAULT_DIR
    keep: int = 10
    #: hours between scheduled backups; 0 disables the schedule
    interval_hours: int = 24
    embeddings: bool = True


@dataclass(frozen=True, slots=True)
class BackupSettings:
    """``<Backup>`` config: tools and default options.

    The dataclass defaults are inert (no schedule, no state file), so apps built in tests
    never back up on their own; :meth:`from_config` enables both.
    """

    defaults: BackupOptions = field(default_factory=lambda: BackupOptions(interval_hours=0))
    #: JSON file with the options chosen in the UI (``None``: not persisted)
    state_file: Path | None = None
    #: container running PostgreSQL with the client tools; empty: local binaries
    container: str = DEFAULT_CONTAINER
    #: docker CLI; ``None``: the first of :data:`DOCKER_CANDIDATES` that works
    docker: str | None = None

    @classmethod
    def from_config(cls, config: dict[str, Any]) -> Self:
        """Read ``<Backup>`` from the full config.

        Keys: ``Dir``, ``Keep``, ``IntervalHours``, ``Embeddings``, ``StateFile``,
        ``Container`` and ``Docker``.
        """
        section: dict[str, Any] = config.get("Backup", {})
        base = BackupOptions()
        embeddings = str(section.get("Embeddings", "true")).lower() not in {"0", "false", "no"}
        return cls(
            defaults=BackupOptions(
                directory=resolve_path(config, section.get("Dir", DEFAULT_DIR)),
                keep=int(section.get("Keep", base.keep)),
                interval_hours=int(section.get("IntervalHours", base.interval_hours)),
                embeddings=embeddings,
            ),
            state_file=resolve_path(config, section.get("StateFile", DEFAULT_STATE_FILE)),
            container=str(section.get("Container", DEFAULT_CONTAINER)),
            docker=str(section["Docker"]) if section.get("Docker") else None,
        )

    def options(self) -> BackupOptions:
        """Return the options chosen in the UI, or the configured defaults."""
        if self.state_file is None or not self.state_file.is_file():
            return self.defaults
        try:
            stored = json.loads(self.state_file.read_text())
            return replace(
                self.defaults,
                directory=Path(stored.get("directory", self.defaults.directory)),
                keep=int(stored.get("keep", self.defaults.keep)),
                interval_hours=int(stored.get("interval_hours", self.defaults.interval_hours)),
                embeddings=bool(stored.get("embeddings", self.defaults.embeddings)),
            )
        except (OSError, ValueError, TypeError) as exc:
            log.warning("ignoring unreadable %s: %s", self.state_file, exc)
            return self.defaults

    def save_options(self, options: BackupOptions) -> None:
        """Persist ``options`` (no-op without a state file)."""
        if self.state_file is None:
            return
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        data = asdict(options) | {"directory": str(options.directory)}
        self.state_file.write_text(json.dumps(data, indent=2) + "\n")


@dataclass(frozen=True, slots=True)
class BackupInfo:
    """What wrote a backup and the schema it holds (stored next to the archive)."""

    yamm_version: str
    #: Alembic revision of the dumped database; ``None`` if it could not be read
    revision: str | None
    database: str
    embeddings: bool = True
    #: how far the archive was checked (:data:`VERIFIED_LIST`, :data:`VERIFIED_RESTORE`)
    verified: str | None = None
    #: when (ISO 8601, UTC)
    verified_at: str | None = None


@dataclass(frozen=True, slots=True)
class VerifyResult:
    """What a test restore found."""

    #: the schema revision of the restored copy
    revision: str | None
    #: rows of ``catalog_images`` in it
    images: int


@dataclass(frozen=True, slots=True)
class BackupFile:
    """A backup archive in the backup folder."""

    path: Path
    size: int
    created: datetime
    #: ``None`` for archives written before YAMM 0.3 (or without their JSON file)
    info: BackupInfo | None = None


def info_path(archive: Path) -> Path:
    """Return the JSON file describing ``archive``."""
    return archive.with_name(archive.name + INFO_SUFFIX)


def read_info(archive: Path) -> BackupInfo | None:
    """Return the description of ``archive``, ``None`` if it is missing or unreadable."""
    try:
        data = json.loads(info_path(archive).read_text())
        return BackupInfo(
            yamm_version=str(data["yamm_version"]),
            revision=data.get("revision"),
            database=str(data["database"]),
            embeddings=bool(data.get("embeddings", True)),
            verified=data.get("verified"),
            verified_at=data.get("verified_at"),
        )
    except OSError, ValueError, KeyError, TypeError:
        return None


def write_info(archive: Path, info: BackupInfo) -> None:
    """Store the description of ``archive`` next to it."""
    info_path(archive).write_text(json.dumps(asdict(info), indent=2) + "\n")


@dataclass(frozen=True, slots=True)
class PgTools:
    """How to run the PostgreSQL client tools: in a container (``docker``) or locally."""

    container: str | None = None
    docker: str = "docker"

    def command(
        self,
        tool: str,
        db: DatabaseSettings,
        *args: str,
        database: str | None = None,
        connect: bool = True,
    ) -> tuple[list[str], dict[str, str]]:
        """Return the command line and environment running ``tool`` against ``db``.

        ``database`` overrides the database name (e.g. a restore into another database);
        ``connect=False`` leaves out the connection options (``pg_restore --list``).
        """
        url = make_url(db.url)
        target = ["-U", url.username or "postgres", "-d", database or url.database or "yamm"]
        if not connect:
            target = []
        if self.container:
            prefix = [self.docker, "exec", "-i"]
            if url.password and connect:
                prefix += ["-e", f"PGPASSWORD={url.password}"]
            return [*prefix, self.container, tool, *target, *args], dict(os.environ)
        env = dict(os.environ)
        if url.password:
            env["PGPASSWORD"] = url.password
        server = []
        if connect and url.host:
            server += ["-h", url.host]
        if connect and url.port:
            server += ["-p", str(url.port)]
        return [tool, *server, *target, *args], env


def find_tools(settings: BackupSettings) -> PgTools:
    """Return working client tools or raise :class:`BackupError` saying what is missing."""
    if not settings.container:
        if shutil.which("pg_dump") is None:
            raise BackupError("pg_dump not found (set <Backup> Container or install it)")
        return PgTools()
    candidates = (settings.docker,) if settings.docker else DOCKER_CANDIDATES
    errors = []
    for docker in candidates:
        if shutil.which(docker) is None:
            continue
        probe = [docker, "exec", settings.container, "pg_dump", "--version"]
        try:
            done = subprocess.run(
                probe,
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            errors.append(f"{docker}: {exc}")
            continue
        if done.returncode == 0:
            return PgTools(container=settings.container, docker=docker)
        errors.append(f"{docker}: {(done.stderr or done.stdout).strip()}")
    detail = "; ".join(errors) or "no docker CLI found"
    raise BackupError(f"pg_dump in container {settings.container!r} not reachable: {detail}")


def _file(path: Path) -> BackupFile:
    stat = path.stat()
    created = datetime.fromtimestamp(stat.st_mtime).astimezone()
    return BackupFile(path, stat.st_size, created, read_info(path))


def archive_database(path: Path) -> str | None:
    """Return the database a backup archive was made of (from its name), if it is one."""
    match = ARCHIVE_RE.fullmatch(path.name)
    return match["database"] if match else None


def list_backups(directory: Path, database: str = "yamm") -> list[BackupFile]:
    """Return the backups of ``database`` in ``directory``, newest first."""
    if not directory.is_dir():
        return []
    found = [
        _file(path)
        for path in directory.glob(f"{database}-*{SUFFIX}")
        if archive_database(path) == database
    ]
    return sorted(found, key=lambda b: (b.created, b.path.name), reverse=True)


def prune(directory: Path, keep: int, database: str = "yamm") -> list[Path]:
    """Delete all but the newest ``keep`` backups of ``database``; return the deleted files."""
    gone = [b.path for b in list_backups(directory, database)[max(keep, 1) :]]
    for path in gone:
        path.unlink(missing_ok=True)
        info_path(path).unlink(missing_ok=True)
    return gone


def _run(cmd: list[str], env: dict[str, str], *, stdin: Path | None, stdout: Path | None) -> None:
    """Run a client tool with files as stdin/stdout; raise :class:`BackupError` on failure."""
    log.info("running %s", " ".join(c for c in cmd if not c.startswith("PGPASSWORD=")))
    with (
        open(stdin, "rb") if stdin else open(os.devnull, "rb") as source,
        open(stdout, "wb") if stdout else open(os.devnull, "wb") as target,
    ):
        done = subprocess.run(
            cmd, stdin=source, stdout=target, stderr=subprocess.PIPE, env=env, check=False
        )
    if done.returncode != 0:
        message = done.stderr.decode(errors="replace").strip()
        raise BackupError(f"{Path(cmd[0]).name} failed ({done.returncode}): {message}")


def database_of(db: DatabaseSettings) -> str:
    """Return the database name of ``db``."""
    return make_url(db.url).database or "yamm"


def schema_revision(tools: PgTools, db: DatabaseSettings) -> str | None:
    """Return the Alembic revision of ``db`` (via ``psql``), ``None`` if it cannot be read."""
    cmd, env = tools.command("psql", db, "-tAc", "SELECT version_num FROM alembic_version")
    try:
        done = subprocess.run(cmd, capture_output=True, env=env, check=False)
    except OSError as exc:
        log.warning("cannot read the schema revision: %s", exc)
        return None
    if done.returncode != 0:
        log.warning("cannot read the schema revision: %s", done.stderr.decode(errors="replace"))
        return None
    return done.stdout.decode(errors="replace").strip() or None


def create_backup(
    tools: PgTools, db: DatabaseSettings, directory: Path, *, embeddings: bool = True
) -> BackupFile:
    """Dump ``db`` into a new archive in ``directory`` (blocking: use a thread).

    The archive's :class:`BackupInfo` (YAMM version, schema revision) is written next to it.
    """
    from yamm import __version__

    directory.mkdir(parents=True, exist_ok=True)
    revision = schema_revision(tools, db)
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    target = directory / f"{database_of(db)}-{stamp}{SUFFIX}"
    partial = target.with_name(target.name + ".part")
    args = ["-Fc", "--no-owner"]
    if not embeddings:
        args.extend(f"--exclude-table-data={table}" for table in EMBEDDING_TABLES)
    cmd, env = tools.command("pg_dump", db, *args)
    try:
        _run(cmd, env, stdin=None, stdout=partial)
        partial.replace(target)
    finally:
        partial.unlink(missing_ok=True)
    try:
        verify_listing(tools, db, target)
    except BackupError as exc:
        target.unlink(missing_ok=True)
        raise BackupError(f"the new backup is not readable and was deleted: {exc}") from exc
    write_info(
        target,
        BackupInfo(
            __version__,
            revision,
            database_of(db),
            embeddings,
            verified=VERIFIED_LIST,
            verified_at=datetime.now(UTC).isoformat(timespec="seconds"),
        ),
    )
    backup = _file(target)
    log.info("backup written: %s (%d bytes)", target, backup.size)
    return backup


def restore_backup(
    tools: PgTools, db: DatabaseSettings, archive: Path, *, database: str | None = None
) -> None:
    """Replace the contents of ``db`` (or ``database``) by ``archive`` in one transaction."""
    args = ["--clean", "--if-exists", "--no-owner", "--single-transaction"]
    cmd, env = tools.command("pg_restore", db, *args, database=database)
    _run(cmd, env, stdin=archive, stdout=None)


def list_archive(tools: PgTools, db: DatabaseSettings, archive: Path) -> str:
    """Return the table of contents of ``archive`` (``pg_restore --list``)."""
    cmd, env = tools.command("pg_restore", db, "--list", connect=False)
    with open(archive, "rb") as source:
        done = subprocess.run(cmd, stdin=source, capture_output=True, env=env, check=False)
    if done.returncode != 0:
        raise BackupError(done.stderr.decode(errors="replace").strip())
    return done.stdout.decode(errors="replace")


def verify_listing(tools: PgTools, db: DatabaseSettings, archive: Path) -> None:
    """Check that ``pg_restore`` can read ``archive`` and that it holds the catalog tables."""
    contents = list_archive(tools, db, archive)
    if "TABLE public catalog_images" not in contents:
        raise BackupError(f"{archive.name} holds no catalog (table catalog_images missing)")


def _sql(
    tools: PgTools, db: DatabaseSettings, database: str, sql: str, *, scalar: bool = False
) -> str:
    """Run ``sql`` in ``database`` with ``psql``; return its output."""
    flags = ["-v", "ON_ERROR_STOP=1", "-qtA" if scalar else "-q", "-c", sql]
    cmd, env = tools.command("psql", db, *flags, database=database)
    done = subprocess.run(cmd, capture_output=True, env=env, check=False)
    if done.returncode != 0:
        raise BackupError(f"psql failed: {done.stderr.decode(errors='replace').strip()}")
    return done.stdout.decode(errors="replace").strip()


def verify_restore(
    tools: PgTools, db: DatabaseSettings, archive: Path, info: BackupInfo | None = None
) -> VerifyResult:
    """Restore ``archive`` into a scratch database, check it and drop the database again.

    The catalog itself is not touched. Fails with :class:`BackupError` if the restore
    fails, the restored schema revision differs from the one noted in ``info`` or the copy
    holds no ``catalog_images`` table. The scratch database is ``<database>_verify_test``
    and needs the same rights as a restore (``CREATE DATABASE``, the ``vector`` extension).
    """
    scratch = f"{database_of(db)}{VERIFY_SUFFIX}"
    quoted = f'"{scratch}"'
    copy = replace(db, url=make_url(db.url).set(database=scratch).render_as_string(False))
    _sql(tools, db, "postgres", f"DROP DATABASE IF EXISTS {quoted} WITH (FORCE)")
    _sql(tools, db, "postgres", f"CREATE DATABASE {quoted}")
    try:
        restore_backup(tools, db, archive, database=scratch)
        revision = schema_revision(tools, copy)
        if info and info.revision and revision != info.revision:
            raise BackupError(f"restored schema {revision}, the backup says {info.revision}")
        images = int(_sql(tools, db, scratch, "SELECT count(*) FROM catalog_images", scalar=True))
    finally:
        _sql(tools, db, "postgres", f"DROP DATABASE IF EXISTS {quoted} WITH (FORCE)")
    return VerifyResult(revision, images)


def record_verification(archive: Path, info: BackupInfo | None) -> BackupInfo | None:
    """Note in the archive's JSON file that it was restored for a test (needs ``info``)."""
    if info is None:
        return None
    done = replace(
        info,
        verified=VERIFIED_RESTORE,
        verified_at=datetime.now(UTC).isoformat(timespec="seconds"),
    )
    write_info(archive, done)
    return done


def restorable(info: BackupInfo | None) -> tuple[bool, str]:
    """Return whether this YAMM can restore a backup, and a line saying why.

    A backup whose schema revision is unknown here was written by a newer YAMM: its
    tables may have columns this version does not know, so it is refused. Older ones are
    migrated after restoring; archives without a description predate the check.
    """
    from yamm import __version__
    from yamm.initdb import SchemaAge, schema_age

    if info is None:
        return True, "no version stored (older backup): migrated after restoring if needed"
    made = f"made by YAMM {info.yamm_version}, schema {info.revision or 'unknown'}"
    if info.revision is None:
        return True, f"{made}: migrated after restoring if needed"
    match schema_age(info.revision):
        case SchemaAge.CURRENT:
            return True, f"{made}: the schema of this YAMM ({__version__})"
        case SchemaAge.OLDER:
            return True, f"{made}: older schema, migrated to this YAMM ({__version__})"
        case SchemaAge.NEWER:
            return False, f"{made}: schema unknown to this YAMM ({__version__}), update it first"


# --- command line --------------------------------------------------------------------------


def _load(config_file: Path) -> tuple[dict[str, Any], BackupSettings]:
    config = load_config(config_file)
    return config, BackupSettings.from_config(config)


@friendly_errors
def main(argv: list[str] | None = None) -> None:
    """``yamm-backup``: write a backup now (the server does this on a schedule too)."""
    from yamm.shared.catalogs import (
        CatalogError,
        CatalogManager,
        CatalogSettings,
        add_catalog_argument,
        catalog_database,
    )

    parser = argparse.ArgumentParser(description="Back up the YAMM database (pg_dump).")
    parser.add_argument("-c", "--config", type=Path, default=config_path())
    add_catalog_argument(parser)
    parser.add_argument("--all", action="store_true", help="back up every catalog")
    parser.add_argument("--dir", type=Path, help="backup folder (default: the chosen one)")
    parser.add_argument(
        "--no-embeddings",
        action="store_true",
        help="leave out the embeddings (CNN, semantic search)",
    )
    args = parser.parse_args(argv)
    configure_logging("INFO")
    config, settings = _load(args.config)
    try:
        if args.all:
            catalogs = CatalogSettings.from_config(config)
            listed = asyncio.run(CatalogManager(catalogs).list_catalogs())
            targets = [catalogs.settings_for(c.database) for c in listed]
        else:
            targets = [catalog_database(config, args.catalog)]
    except CatalogError as exc:
        sys.exit(str(exc))
    options = settings.options()
    directory = args.dir.absolute() if args.dir else options.directory
    try:
        tools = find_tools(settings)
        for db in targets:
            backup = create_backup(
                tools, db, directory, embeddings=options.embeddings and not args.no_embeddings
            )
            for path in prune(directory, options.keep, database_of(db)):
                log.info("deleted old backup %s", path.name)
            print(backup.path)
    except BackupError as exc:
        sys.exit(f"backup failed: {exc}")


def _server_holding(db: DatabaseSettings) -> str | None:
    """Describe the YAMM server using ``db`` (it holds the instance lock), if any."""
    from yamm.shared.database import create_engine
    from yamm.shared.instance import lock_holder

    async def check() -> str | None:
        engine = create_engine(db)
        try:
            return await lock_holder(engine)
        finally:
            await engine.dispose()

    return asyncio.run(check())


@friendly_errors
def restore_main(argv: list[str] | None = None) -> None:
    """``yamm-restore``: replace a catalog by a backup (a safety backup comes first).

    The target is the catalog the archive was made of (from its name), ``--catalog``
    or else the catalog in use; the database of a deleted catalog is created again.
    """
    from yamm.shared.catalogs import CatalogError, CatalogManager, CatalogSettings

    parser = argparse.ArgumentParser(description="Restore a YAMM catalog from a backup.")
    parser.add_argument("archive", type=Path, help="a <database>-*.dump file")
    parser.add_argument("-c", "--config", type=Path, default=config_path())
    parser.add_argument(
        "--catalog", metavar="NAME", help="restore into this catalog (default: the archive's)"
    )
    parser.add_argument("--list", action="store_true", help="only show the archive's contents")
    parser.add_argument(
        "--verify",
        action="store_true",
        help="test-restore into a scratch database, the catalog is not touched",
    )
    parser.add_argument("-y", "--yes", action="store_true", help="do not ask for confirmation")
    parser.add_argument("--force", action="store_true", help="even if a server uses the database")
    parser.add_argument(
        "--ignore-version", action="store_true", help="even a backup of a newer YAMM version"
    )
    args = parser.parse_args(argv)
    configure_logging("INFO")
    config, settings = _load(args.config)
    if not args.archive.is_file():
        sys.exit(f"no such file: {args.archive}")
    catalogs = CatalogSettings.from_config(config)
    manager = CatalogManager(catalogs)
    try:
        if args.catalog:
            name = asyncio.run(manager.find(args.catalog)).database
        elif (made_of := archive_database(args.archive)) and catalogs.is_catalog_database(made_of):
            name = made_of
        else:
            name = catalogs.active()
    except CatalogError as exc:
        sys.exit(str(exc))
    db = catalogs.settings_for(name)
    ok, reason = restorable(read_info(args.archive))
    print(f"{args.archive.name}: {reason}")
    try:
        tools = find_tools(settings)
        if args.list:
            print(list_archive(tools, db, args.archive))
            return
        if args.verify:
            info = read_info(args.archive)
            result = verify_restore(tools, db, args.archive, info)
            record_verification(args.archive, info)
            print(f"restorable: schema {result.revision}, {result.images} images")
            return
        if not ok and not args.ignore_version:
            sys.exit("refused: update YAMM first (or --ignore-version)")
        exists = asyncio.run(manager.exists(name))
        if exists and (holder := _server_holding(db)) is not None and not args.force:
            sys.exit(f"a YAMM server uses the database ({holder}): stop it first")
        if not args.yes:
            what = f"Replace database {name!r}" if exists else f"Create database {name!r} from"
            answer = input(f"{what} by {args.archive.name}? [ja/NEIN] ")
            if answer.strip().lower() not in {"ja", "j", "yes", "y"}:
                sys.exit("aborted")
        if exists:
            safety = create_backup(tools, db, settings.options().directory, embeddings=True)
            print(f"safety backup of the current state: {safety.path}")
        else:
            asyncio.run(manager.create_database(name))
        restore_backup(tools, db, args.archive)
    except BackupError as exc:
        sys.exit(f"restore failed: {exc}")

    from yamm.initdb import create_schema
    from yamm.shared.db_maintenance import analyze_catalog

    # an older backup gets the migrations added since
    asyncio.run(create_schema(db))
    # pg_restore leaves the planner without statistics
    asyncio.run(analyze_catalog(db))
    from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
    from yamm.apps.thumbnail_viewer.thumbnail_cache import drop_catalog

    # the image ids now belong to the backup: thumbnails of the replaced state would mislead
    drop_catalog(ThumbnailViewerSettings.from_config(config).cache_dir, name)
    print(f"restored {args.archive.name} into {name!r}")
