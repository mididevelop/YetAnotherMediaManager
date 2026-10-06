"""Bring the database schema up to date via Alembic migrations (``yamm-initdb``)."""

import argparse
import asyncio
import importlib
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import inspect

from yamm.shared.config import config_path, load_config
from yamm.shared.database import Base, DatabaseSettings, create_engine
from yamm.shared.logging import configure_logging, get_logger

log = get_logger(__name__)

#: Modules defining ORM models; importing them registers their tables on ``Base``.
MODEL_MODULES = (
    "yamm.apps.duplicate_finder.models",
    "yamm.apps.prompt_manager.models",
    "yamm.apps.thumbnail_viewer.models",
    "yamm.apps.upscaler.models",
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


async def create_schema(settings: DatabaseSettings, revision: str = "head") -> list[str]:
    """Upgrade the schema to ``revision``; return the tables present afterwards."""
    # env.py runs its own event loop, so Alembic must not share ours.
    await asyncio.to_thread(command.upgrade, alembic_config(settings.url), revision)
    engine = create_engine(settings)
    try:
        async with engine.connect() as conn:
            return await conn.run_sync(lambda sync: sorted(inspect(sync).get_table_names()))
    finally:
        await engine.dispose()


def main(argv: list[str] | None = None) -> None:
    """Command-line entry point."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-c", "--config", type=Path, default=config_path())
    args = parser.parse_args(argv)

    configure_logging("INFO")
    settings = DatabaseSettings.from_config(load_config(args.config).get("Database", {}))
    tables = asyncio.run(create_schema(settings))
    log.info("database ready: %s", ", ".join(tables))
