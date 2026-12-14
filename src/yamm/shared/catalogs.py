"""Several catalogs: each one is a PostgreSQL database of its own on the same server.

The database of ``<Database> Url`` is the default catalog ("Standard"); further catalogs
are databases named after it, e.g. ``yamm_privat`` and ``yamm_arbeit`` next to ``yamm``.
Display name, colour and options live in the catalog's own table ``catalog_info`` (one
row), so they travel with backups; the list of catalogs comes from ``pg_database``. The
catalog in use (switched in the UI, ``yamm-catalog use``) is stored in a small JSON file;
the command line tools work on it unless ``--catalog`` names another one.

Database names ending in ``_test`` or ``_e2e`` belong to the test suite, which drops
them: a catalog called "Test" therefore gets ``yamm_test_cat``.
"""

import argparse
import asyncio
import json
import re
import unicodedata
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any, Self

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Integer,
    SmallInteger,
    String,
    Text,
    false,
    func,
    make_url,
    select,
    text,
    update,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.orm import Mapped, mapped_column

from yamm.shared.catalog_profile import (
    DEFAULT_KIND,
    CatalogKind,
    Feature,
    UnknownKindError,
    features_of,
    has_feature,
    parse_kind,
)
from yamm.shared.config import ConfigDict, resolve_path
from yamm.shared.database import Base, DatabaseSettings, create_engine
from yamm.shared.db_maintenance import analyze_changed
from yamm.shared.logging import get_logger

log = get_logger(__name__)

DEFAULT_STATE_FILE = Path("var/catalog.json")
DEFAULT_NAME = "Standard"
#: database name suffixes reserved for throw-away test databases
RESERVED_SUFFIXES = ("_test", "_e2e")
#: appended to a catalog database name that would end in a reserved suffix
RESERVED_ESCAPE = "_cat"
MAX_DATABASE_NAME = 63
MAX_NAME = 64
#: colours given to new catalogs in turn (Tailwind 500 shades)
PALETTE = ("#0ea5e9", "#10b981", "#f59e0b", "#f43f5e", "#8b5cf6", "#14b8a6", "#f97316")
EMBEDDING_BATCH = 500
#: images per numbered folder unless the catalog says otherwise
DEFAULT_FOLDER_LIMIT = 2500
#: days between two scheduled maintenance runs unless the catalog says otherwise
DEFAULT_MAINTENANCE_DAYS = 7
#: hour of the day (server time) from which a due maintenance run may start
DEFAULT_MAINTENANCE_HOUR = 3
#: most folders a catalog may hide in the folder view (or mark as variant folders)
MAX_HIDDEN_DIRS = 1000
#: columns of ``catalog_info`` and their value in a catalog not migrated to them yet
_OPTIONS: dict[str, object] = {
    "kind": DEFAULT_KIND.value,
    "folder_split": False,
    "hotfolder": False,
    "folder_limit": DEFAULT_FOLDER_LIMIT,
    "maintenance_days": DEFAULT_MAINTENANCE_DAYS,
    "maintenance_hour": DEFAULT_MAINTENANCE_HOUR,
    "maintenance_at": None,
    "maintenance_result": None,
    "hidden_dirs": (),
    "variant_dirs": (),
}
_UMLAUTS = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"})


class CatalogInfo(Base):
    """Name, colour and options of the catalog stored in this database (a single row)."""

    __tablename__ = "catalog_info"
    __table_args__ = (
        CheckConstraint("id = 1", name="ck_catalog_info_single_row"),
        CheckConstraint(
            "kind IN ('generative', 'digital_art', 'photo', 'mixed')", name="ck_catalog_info_kind"
        ),
    )

    id: Mapped[int] = mapped_column(SmallInteger, primary_key=True, default=1)
    name: Mapped[str] = mapped_column(Text)
    color: Mapped[str | None] = mapped_column(String(16))
    #: the catalog type (:class:`~yamm.shared.catalog_profile.CatalogKind`): its features
    kind: Mapped[str] = mapped_column(
        Text, default=DEFAULT_KIND.value, server_default=DEFAULT_KIND.value
    )
    #: no XMP export and no deleting into the trash: the files belong to other catalogs too
    protect_files: Mapped[bool] = mapped_column(Boolean, default=False)
    #: the folder view may split numbered folders (``NN_name``) at a limit of images
    folder_split: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    #: a watched folder named ``hotfolder`` unpacks archives into its numbered siblings
    hotfolder: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    #: images per numbered folder (hotfolder, default of "Ordner aufteilen")
    folder_limit: Mapped[int] = mapped_column(
        Integer, default=DEFAULT_FOLDER_LIMIT, server_default=str(DEFAULT_FOLDER_LIMIT)
    )
    #: days between two scheduled maintenance runs (0: none, only on demand)
    maintenance_days: Mapped[int] = mapped_column(
        Integer, default=DEFAULT_MAINTENANCE_DAYS, server_default=str(DEFAULT_MAINTENANCE_DAYS)
    )
    #: hour of the day (server time) from which a due run may start
    maintenance_hour: Mapped[int] = mapped_column(
        SmallInteger, default=DEFAULT_MAINTENANCE_HOUR, server_default=str(DEFAULT_MAINTENANCE_HOUR)
    )
    #: end of the last maintenance run and what it did
    maintenance_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    maintenance_result: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    #: folders (and everything below) the folder view does not show in this catalog
    hidden_dirs: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list, server_default="{}")
    #: folders (and everything below) whose images are no duplicates of each other
    variant_dirs: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list, server_default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CatalogError(ValueError):
    """A catalog cannot be created, found, changed or deleted (the message says why)."""


@dataclass(frozen=True, slots=True)
class Catalog:
    """A catalog as listed: its database and the contents of ``catalog_info``."""

    database: str
    name: str
    color: str | None = None
    protect_files: bool = False
    created_at: datetime | None = None
    #: the database of ``<Database> Url``: it cannot be deleted
    default: bool = False
    folder_split: bool = False
    hotfolder: bool = False
    folder_limit: int = DEFAULT_FOLDER_LIMIT
    maintenance_days: int = DEFAULT_MAINTENANCE_DAYS
    maintenance_hour: int = DEFAULT_MAINTENANCE_HOUR
    #: end of the last maintenance run (``None``: never maintained)
    maintenance_at: datetime | None = None
    #: what the last run did (see :class:`yamm.shared.db_maintenance.MaintenanceResult`)
    maintenance_result: dict[str, Any] | None = None
    #: folders the folder view hides in this catalog (absolute, sorted; only display)
    hidden_dirs: tuple[str, ...] = ()
    #: folders whose images the duplicate scan does not compare with each other
    variant_dirs: tuple[str, ...] = ()
    #: the catalog type: which features the catalog offers
    kind: CatalogKind = DEFAULT_KIND

    @property
    def features(self) -> frozenset[Feature]:
        """Return the features the catalog offers (by its type)."""
        return features_of(self.kind)

    @property
    def splits_folders(self) -> bool:
        """Whether "Ordner aufteilen" is in effect: switched on and offered by the type."""
        return self.folder_split and has_feature(self, Feature.FOLDER_SPLIT)

    @property
    def uses_hotfolder(self) -> bool:
        """Whether the hotfolder is in effect: switched on and offered by the type."""
        return self.hotfolder and has_feature(self, Feature.FOLDER_SPLIT)


@dataclass(frozen=True, slots=True)
class CatalogSettings:
    """Where the catalogs live: the default catalog's database and the state file."""

    base: DatabaseSettings = DatabaseSettings()
    #: JSON file naming the catalog in use (``None``: always the default catalog)
    state_file: Path | None = None
    #: appended to new catalog databases (``<Database> CatalogSuffix``; tests use ``_test``)
    suffix: str = ""

    @classmethod
    def from_config(cls, config: ConfigDict) -> Self:
        """Read ``<Database>`` (``Url``, ``CatalogSuffix``, ``CatalogStateFile``)."""
        section: dict[str, Any] = config.get("Database", {})
        return cls(
            base=DatabaseSettings.from_config(section),
            state_file=resolve_path(config, section.get("CatalogStateFile", DEFAULT_STATE_FILE)),
            suffix=str(section.get("CatalogSuffix", "")),
        )

    @property
    def default_database(self) -> str:
        """Return the default catalog's database name."""
        return make_url(self.base.url).database or "yamm"

    def database_name(self, name: str) -> str:
        """Return the database name for a new catalog called ``name``."""
        slug = unicodedata.normalize("NFKD", name.strip().lower().translate(_UMLAUTS))
        slug = re.sub(r"[^a-z0-9]+", "_", slug.encode("ascii", "ignore").decode()).strip("_")
        if not slug:
            raise CatalogError(f"no usable letters or digits in {name!r}")
        prefix = f"{self.default_database}_"
        room = MAX_DATABASE_NAME - len(prefix) - len(self.suffix) - len(RESERVED_ESCAPE)
        database = prefix + slug[:room].rstrip("_")
        if not self.suffix and database.endswith(RESERVED_SUFFIXES):
            database += RESERVED_ESCAPE
        return database + self.suffix

    def is_catalog_database(self, database: str) -> bool:
        """Whether ``database`` may hold a catalog (by its name)."""
        if database == self.default_database:
            return True
        prefix = f"{self.default_database}_"
        if not database.startswith(prefix) or not database.endswith(self.suffix):
            return False
        return bool(self.suffix) or not database.endswith(RESERVED_SUFFIXES)

    def settings_for(self, database: str) -> DatabaseSettings:
        """Return connection settings for the catalog stored in ``database``."""
        url = make_url(self.base.url).set(database=database)
        return replace(self.base, url=url.render_as_string(hide_password=False))

    def active(self) -> str:
        """Return the database of the catalog in use (default: the default catalog)."""
        if self.state_file is None or not self.state_file.is_file():
            return self.default_database
        try:
            database = json.loads(self.state_file.read_text()).get("database")
        except (OSError, ValueError, AttributeError) as exc:
            log.warning("ignoring unreadable %s: %s", self.state_file, exc)
            return self.default_database
        if isinstance(database, str) and self.is_catalog_database(database):
            return database
        return self.default_database

    def set_active(self, database: str) -> None:
        """Remember ``database`` as the catalog in use (no-op without a state file)."""
        if self.state_file is None:
            return
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        self.state_file.write_text(json.dumps({"database": database}, indent=2) + "\n")


async def read_catalog(engine: AsyncEngine, database: str, *, default: bool) -> Catalog | None:
    """Read ``catalog_info`` through ``engine`` (``None``: no catalog in ``database``).

    The default catalog is listed even before its migration added ``catalog_info``.
    """
    try:
        async with engine.connect() as conn:
            present = set(
                (
                    await conn.execute(
                        text(
                            "SELECT column_name FROM information_schema.columns"
                            " WHERE table_name = 'catalog_info'"
                        )
                    )
                ).scalars()
            )
            # options of later migrations read as their default until yamm-initdb adds them
            options = [o for o in _OPTIONS if o in present]
            columns = ", ".join(["name", "color", "protect_files", "created_at", *options])
            row = (
                (await conn.execute(text(f"SELECT {columns} FROM catalog_info WHERE id = 1")))
                .mappings()
                .first()
            )
    except DBAPIError:
        row = None  # no catalog_info: not a catalog (or not migrated yet)
    if row is None:
        return Catalog(database, DEFAULT_NAME, default=True) if default else None
    values = dict(row)
    for dirs in ("hidden_dirs", "variant_dirs"):
        values[dirs] = tuple(values.get(dirs) or ())
    values["kind"] = _read_kind(values.get("kind", DEFAULT_KIND.value), database)
    return Catalog(
        database,
        values["name"],
        values["color"],
        values["protect_files"],
        values["created_at"],
        default,
        **{o: values.get(o, fallback) for o, fallback in _OPTIONS.items()},
    )


def _read_kind(value: object, database: str) -> CatalogKind:
    try:
        return parse_kind(str(value))
    except UnknownKindError:
        log.warning("catalog %r: unknown type %r, read as %s", database, value, DEFAULT_KIND)
        return DEFAULT_KIND


def _check_kind(kind: str | CatalogKind) -> CatalogKind:
    try:
        return parse_kind(kind)
    except UnknownKindError as exc:
        raise CatalogError(str(exc)) from None


def _check_limit(limit: int) -> int:
    if not 1 <= limit <= 1_000_000:
        raise CatalogError(f"images per folder must be between 1 and 1000000, not {limit}")
    return limit


def _check_maintenance(days: int | None, hour: int | None) -> None:
    if days is not None and not 0 <= days <= 365:
        raise CatalogError(f"maintenance interval must be between 0 and 365 days, not {days}")
    if hour is not None and not 0 <= hour <= 23:
        raise CatalogError(f"maintenance hour must be between 0 and 23, not {hour}")


#: the folder lists of ``catalog_info`` (``hidden_dirs``, ``variant_dirs``)
DIR_LISTS = ("hidden_dirs", "variant_dirs")


def normalise_dirs(paths: Sequence[str], what: str = "listed") -> list[str]:
    """Return ``paths`` as absolute folders without trailing slash, sorted, no duplicates.

    ``what`` names the list in errors (``hidden``, ``variant``).
    """
    folders = set()
    for raw in paths:
        path = PurePosixPath(raw.strip())
        if not path.is_absolute() or str(path) == "/":
            raise CatalogError(f"a {what} folder must be an absolute path below /, not {raw!r}")
        folders.add(str(path))
    if len(folders) > MAX_HIDDEN_DIRS:
        raise CatalogError(f"at most {MAX_HIDDEN_DIRS} {what} folders, not {len(folders)}")
    return sorted(folders)


def normalise_hidden_dirs(paths: Sequence[str]) -> list[str]:
    """Return the hidden folders ``paths`` normalised (see :func:`normalise_dirs`)."""
    return normalise_dirs(paths, "hidden")


async def change_dir_lists(session: AsyncSession, change: Callable[[str], str | None]) -> int:
    """Rewrite every entry of the folder lists (:data:`DIR_LISTS`) of the session's catalog.

    ``change`` returns an entry's new path, or ``None`` to drop it. Lists a catalog has
    no column for yet (not migrated) are skipped. Returns the number of entries changed
    or dropped; the caller commits.
    """
    present = set(
        await session.scalars(
            text(
                "SELECT column_name FROM information_schema.columns"
                " WHERE table_name = 'catalog_info' AND column_name = ANY(:names)"
            ),
            {"names": list(DIR_LISTS)},
        )
    )
    changed = 0
    for name in DIR_LISTS:
        if name not in present:
            continue
        column = getattr(CatalogInfo, name)
        entries = list(await session.scalar(select(column)) or [])
        changes = [change(p) for p in entries]
        diff = sum(c != p for p, c in zip(entries, changes, strict=True))
        kept = [c for c in changes if c is not None]
        if diff:
            await session.execute(
                update(CatalogInfo)
                .values({name: normalise_dirs(kept)})
                .execution_options(synchronize_session=False)
            )
            changed += diff
    return changed


def _quote(database: str) -> str:
    if not re.fullmatch(r"[a-z0-9_]+", database):
        raise CatalogError(f"invalid database name {database!r}")
    return f'"{database}"'


class CatalogManager:
    """List, create, change and delete catalogs (databases on the default catalog's server)."""

    def __init__(self, settings: CatalogSettings) -> None:
        """Remember the settings; connections are opened per call."""
        self.settings = settings

    def _admin(self) -> AsyncEngine:
        # the maintenance database: CREATE/DROP DATABASE cannot run inside the target
        url = make_url(self.settings.base.url).set(database="postgres")
        return create_async_engine(url, isolation_level="AUTOCOMMIT")

    async def _databases(self) -> list[str]:
        engine = self._admin()
        try:
            async with engine.connect() as conn:
                rows = await conn.execute(
                    text("SELECT datname FROM pg_database WHERE NOT datistemplate ORDER BY 1")
                )
                return list(rows.scalars())
        finally:
            await engine.dispose()

    async def exists(self, database: str) -> bool:
        """Whether the database exists on the server."""
        return database in await self._databases()

    async def read(self, database: str) -> Catalog | None:
        """Return the catalog stored in ``database`` (``None``: it holds none)."""
        engine = create_engine(self.settings.settings_for(database))
        try:
            return await read_catalog(
                engine, database, default=database == self.settings.default_database
            )
        finally:
            await engine.dispose()

    async def list_catalogs(self) -> list[Catalog]:
        """Return all catalogs, the default one first, then by name."""
        candidates = [d for d in await self._databases() if self.settings.is_catalog_database(d)]
        found = [c for c in await asyncio.gather(*map(self.read, candidates)) if c]
        return sorted(found, key=lambda c: (not c.default, c.name.casefold()))

    async def find(self, ref: str) -> Catalog:
        """Return the catalog named ``ref`` (display name, database or its short form)."""
        wanted = ref.strip().casefold()
        catalogs = await self.list_catalogs()
        for catalog in catalogs:
            short = catalog.database.removeprefix(f"{self.settings.default_database}_")
            short = short.removesuffix(self.settings.suffix)
            if wanted in {catalog.name.casefold(), catalog.database, short}:
                return catalog
        names = ", ".join(c.name for c in catalogs) or "none"
        raise CatalogError(f"no catalog {ref!r} (catalogs: {names})")

    async def create_database(self, database: str) -> None:
        """Create an empty database (no schema yet), e.g. to restore a deleted catalog."""
        engine = self._admin()
        try:
            async with engine.connect() as conn:
                await conn.execute(text(f"CREATE DATABASE {_quote(database)}"))
        finally:
            await engine.dispose()

    async def create(
        self,
        name: str,
        *,
        color: str | None = None,
        kind: str | CatalogKind = DEFAULT_KIND,
        protect_files: bool = False,
        folder_split: bool = False,
        hotfolder: bool = False,
        folder_limit: int = DEFAULT_FOLDER_LIMIT,
    ) -> Catalog:
        """Create a catalog: a new database, migrated to ``head``, with its ``catalog_info``."""
        from yamm.initdb import create_schema

        name = _check_name(name)
        kind = _check_kind(kind)
        catalogs = await self.list_catalogs()
        if any(c.name.casefold() == name.casefold() for c in catalogs):
            raise CatalogError(f"a catalog called {name!r} exists already")
        database = self.settings.database_name(name)
        if await self.exists(database):
            raise CatalogError(f"database {database!r} exists already")
        if color is None:
            used = {c.color for c in catalogs}
            color = next(
                (c for c in PALETTE if c not in used), PALETTE[len(catalogs) % len(PALETTE)]
            )
        await self.create_database(database)
        try:
            await create_schema(self.settings.settings_for(database))
            await self._write(
                database,
                name=name,
                color=color,
                kind=kind.value,
                protect_files=protect_files,
                folder_split=folder_split,
                hotfolder=hotfolder,
                folder_limit=_check_limit(folder_limit),
            )
        except BaseException:
            await self._drop(database)
            raise
        log.info("catalog %r created in database %r", name, database)
        return await self._get(database)

    async def _get(self, database: str) -> Catalog:
        catalog = await self.read(database)
        if catalog is None:
            raise CatalogError(f"database {database!r} holds no catalog")
        return catalog

    async def _write(self, database: str, **values: object) -> None:
        engine = create_engine(self.settings.settings_for(database))
        try:
            async with engine.begin() as conn:
                sets = ", ".join(f"{key} = :{key}" for key in values)
                await conn.execute(text(f"UPDATE catalog_info SET {sets} WHERE id = 1"), values)
        finally:
            await engine.dispose()

    async def update(
        self,
        database: str,
        *,
        name: str | None = None,
        color: str | None = None,
        kind: str | CatalogKind | None = None,
        protect_files: bool | None = None,
        folder_split: bool | None = None,
        hotfolder: bool | None = None,
        folder_limit: int | None = None,
        maintenance_days: int | None = None,
        maintenance_hour: int | None = None,
        hidden_dirs: Sequence[str] | None = None,
        variant_dirs: Sequence[str] | None = None,
    ) -> Catalog:
        """Change name, colour, type or options (file protection, folders, maintenance).

        A new ``kind`` only hides and refuses features: prompts and options stay stored.

        ``hidden_dirs`` replaces the list of folders the folder view hides,
        ``variant_dirs`` the list of folders whose images are no duplicates of each other.
        """
        values: dict[str, object] = {}
        if name is not None:
            name = _check_name(name)
            others = [c for c in await self.list_catalogs() if c.database != database]
            if any(c.name.casefold() == name.casefold() for c in others):
                raise CatalogError(f"a catalog called {name!r} exists already")
            values["name"] = name
        if color is not None:
            if not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
                raise CatalogError(f"colour must look like #12abef, not {color!r}")
            values["color"] = color.lower()
        if kind is not None:
            values["kind"] = _check_kind(kind).value
        if protect_files is not None:
            values["protect_files"] = protect_files
        if folder_split is not None:
            values["folder_split"] = folder_split
        if hotfolder is not None:
            values["hotfolder"] = hotfolder
        if folder_limit is not None:
            values["folder_limit"] = _check_limit(folder_limit)
        _check_maintenance(maintenance_days, maintenance_hour)
        if maintenance_days is not None:
            values["maintenance_days"] = maintenance_days
        if maintenance_hour is not None:
            values["maintenance_hour"] = maintenance_hour
        if hidden_dirs is not None:
            values["hidden_dirs"] = normalise_hidden_dirs(hidden_dirs)
        if variant_dirs is not None:
            values["variant_dirs"] = normalise_dirs(variant_dirs, "variant")
        if values:
            await self._get(database)
            await self._write(database, **values)
        return await self._get(database)

    async def count_prompts(self, database: str) -> int:
        """Return the number of prompts stored in ``database`` (0 before the table exists)."""
        engine = create_engine(self.settings.settings_for(database))
        try:
            async with engine.connect() as conn:
                if await conn.scalar(text("SELECT to_regclass('prompts')")) is None:
                    return 0
                return await conn.scalar(text("SELECT count(*) FROM prompts")) or 0
        finally:
            await engine.dispose()

    async def _drop(self, database: str) -> None:
        engine = self._admin()
        try:
            async with engine.connect() as conn:
                await conn.execute(text(f"DROP DATABASE IF EXISTS {_quote(database)} WITH (FORCE)"))
        finally:
            await engine.dispose()

    async def delete(self, database: str) -> None:
        """Drop a catalog's database; refused for the default catalog and while in use."""
        from yamm.shared.instance import lock_holder

        if database == self.settings.default_database:
            raise CatalogError("the default catalog cannot be deleted (use yamm-reset)")
        await self._get(database)
        engine = create_engine(self.settings.settings_for(database))
        try:
            holder = await lock_holder(engine)
        finally:
            await engine.dispose()
        if holder is not None:
            raise CatalogError(f"catalog in use by {holder}: stop or switch that server first")
        await self._drop(database)
        if self.settings.active() == database:
            self.settings.set_active(self.settings.default_database)
        log.info("catalog database %r dropped", database)

    async def copy_embeddings(self, source: str, target: str) -> int:
        """Copy the CNN embeddings of ``source`` into ``target`` (existing paths are kept)."""
        src = create_engine(self.settings.settings_for(source))
        dst = create_engine(self.settings.settings_for(target))
        count = text("SELECT count(*) FROM image_embeddings")
        last = 0
        try:
            async with dst.connect() as conn:
                before = await conn.scalar(count) or 0
            while True:
                async with src.connect() as conn:
                    rows = (
                        await conn.execute(
                            text(
                                "SELECT id, file_path, embedding::text, model_name"
                                " FROM image_embeddings WHERE id > :last ORDER BY id LIMIT :n"
                            ),
                            {"last": last, "n": EMBEDDING_BATCH},
                        )
                    ).all()
                if not rows:
                    break
                last = rows[-1][0]
                async with dst.begin() as conn:
                    await conn.execute(
                        text(
                            "INSERT INTO image_embeddings (file_path, embedding, model_name)"
                            " VALUES (:path, CAST(:embedding AS halfvec), :model)"
                            " ON CONFLICT (file_path) DO NOTHING"
                        ),
                        [{"path": p, "embedding": e, "model": m} for _, p, e, m in rows],
                    )
            async with dst.connect() as conn:
                copied = (await conn.scalar(count) or 0) - before
            await analyze_changed(dst)
            return copied
        finally:
            await src.dispose()
            await dst.dispose()


def _check_name(name: str) -> str:
    name = " ".join(name.split())
    if not name:
        raise CatalogError("give the catalog a name")
    if len(name) > MAX_NAME:
        raise CatalogError(f"name longer than {MAX_NAME} characters")
    return name


# --- command line helpers ------------------------------------------------------------------


def add_catalog_argument(parser: argparse.ArgumentParser) -> None:
    """Add ``--catalog`` (name or database; default: the catalog in use)."""
    parser.add_argument(
        "--catalog", metavar="NAME", help="catalog to work on (default: the one in use)"
    )


def catalog_database(config: ConfigDict, ref: str | None = None) -> DatabaseSettings:
    """Return the connection settings of catalog ``ref`` or of the catalog in use.

    Raises :class:`CatalogError` for an unknown ``ref``; call outside an event loop.
    """
    settings = CatalogSettings.from_config(config)
    if ref is None:
        return settings.settings_for(settings.active())
    catalog = asyncio.run(CatalogManager(settings).find(ref))
    return settings.settings_for(catalog.database)


def cli_database(config: ConfigDict, ref: str | None = None) -> DatabaseSettings:
    """Like :func:`catalog_database`, but exit with the message for an unknown catalog."""
    try:
        return catalog_database(config, ref)
    except CatalogError as exc:
        raise SystemExit(str(exc)) from exc
