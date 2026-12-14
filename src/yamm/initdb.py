"""Bring the schema of every catalog up to date via Alembic migrations (``yamm-initdb``)."""

import argparse
import asyncio
import importlib
from enum import StrEnum
from functools import cache
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from alembic.util import CommandError
from sqlalchemy import inspect, make_url

from yamm import __version__
from yamm.shared.cli import friendly_errors
from yamm.shared.config import ConfigDict, config_path, load_config
from yamm.shared.database import Base, DatabaseSettings, create_engine
from yamm.shared.logging import configure_logging, get_logger

log = get_logger(__name__)

#: Modules defining ORM models; importing them registers their tables on ``Base``.
MODEL_MODULES = (
    "yamm.apps.captioner.models",
    "yamm.apps.duplicate_finder.models",
    "yamm.apps.name_tagger.models",
    "yamm.apps.prompt_manager.models",
    "yamm.apps.semantic_search.models",
    "yamm.apps.thumbnail_viewer.models",
    "yamm.apps.upscaler.models",
    "yamm.shared.catalogs",
    "yamm.shared.vector_indexes",
    "yamm.shared.job_store",
)


def load_models() -> list[str]:
    """Import all model modules and return the registered table names."""
    for module in MODEL_MODULES:
        importlib.import_module(module)
    return sorted(Base.metadata.tables)


def alembic_config(url: str) -> Config:
    """Return an Alembic config for the packaged migrations targeting ``url``."""
    cfg = Config()
    cfg.set_main_option("script_location", "yamm:migrations")
    cfg.attributes["database_url"] = url
    return cfg


class SchemaAge(StrEnum):
    """How a database's schema revision relates to the migrations of this YAMM."""

    CURRENT = "current"  # the newest migration
    OLDER = "older"  # known: migrating to ``head`` brings it up to date
    NEWER = "newer"  # unknown here: written by a newer YAMM (or not a YAMM database)


class NewerSchemaError(RuntimeError):
    """The database was migrated by a newer YAMM: this one cannot use or migrate it."""


@cache
def _migrations() -> ScriptDirectory:
    """Return the packaged migrations (read once)."""
    return ScriptDirectory.from_config(alembic_config(""))


def schema_age(revision: str) -> SchemaAge:
    """Compare the Alembic ``revision`` of a database with the packaged migrations."""
    script = _migrations()
    try:
        script.get_revision(revision)
    except CommandError:
        return SchemaAge.NEWER
    return SchemaAge.CURRENT if revision in script.get_heads() else SchemaAge.OLDER


async def create_schema(settings: DatabaseSettings, revision: str = "head") -> list[str]:
    """Upgrade the schema to ``revision``; return the tables present afterwards.

    Raises :class:`NewerSchemaError` when the database's revision is unknown here.
    """
    # env.py runs its own event loop, so Alembic must not share ours.
    try:
        await asyncio.to_thread(command.upgrade, alembic_config(settings.url), revision)
    except CommandError as exc:
        if "Can't locate revision" not in str(exc):
            raise
        raise NewerSchemaError(
            f"catalog {make_url(settings.url).database!r} was migrated by a newer YAMM than "
            f"this one ({__version__}): {exc}. Update YAMM (container: docker compose "
            "--profile app pull yamm, check YAMM_IMAGE in .env) or restore a backup made "
            "by this version"
        ) from exc
    engine = create_engine(settings)
    try:
        async with engine.connect() as conn:
            return await conn.run_sync(lambda sync: sorted(inspect(sync).get_table_names()))
    finally:
        await engine.dispose()


async def migrate_all(config: ConfigDict, ref: str | None = None) -> dict[str, list[str]]:
    """Migrate every catalog (or only ``ref``); return the tables per database."""
    from yamm.shared.catalogs import CatalogManager, CatalogSettings

    catalogs = CatalogSettings.from_config(config)
    manager = CatalogManager(catalogs)
    if ref is not None:
        databases = [(await manager.find(ref)).database]
    else:
        # the default catalog first: it may predate catalog_info
        others = [c.database for c in await manager.list_catalogs() if not c.default]
        databases = [catalogs.default_database, *others]
    return {db: await create_schema(catalogs.settings_for(db)) for db in databases}


@friendly_errors
def main(argv: list[str] | None = None) -> None:
    """Command-line entry point: migrate all catalogs (``--catalog``: only that one)."""
    from yamm.shared.catalogs import CatalogError, add_catalog_argument

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-c", "--config", type=Path, default=config_path())
    add_catalog_argument(parser)
    args = parser.parse_args(argv)

    configure_logging("INFO")
    log.info("YAMM %s: migrating the catalogs", __version__)
    try:
        migrated = asyncio.run(migrate_all(load_config(args.config), args.catalog))
    except (CatalogError, NewerSchemaError) as exc:
        raise SystemExit(str(exc)) from exc
    for database, tables in migrated.items():
        log.info("database %s ready: %s", database, ", ".join(tables))
