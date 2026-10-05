"""Alembic environment: async engine, YAMM config and all registered ORM models.

The database URL is taken from ``config.attributes["database_url"]`` when called
programmatically (see :mod:`yamm.initdb`), otherwise from the ``<Database>`` section of
``$YAMM_CONFIG`` (default ``config/yamm.conf``).
"""

import asyncio
import logging
import os
from pathlib import Path

from alembic import context
from sqlalchemy import Connection, pool
from sqlalchemy.ext.asyncio import create_async_engine

from yamm.initdb import load_models
from yamm.shared.config import load_config
from yamm.shared.database import Base, DatabaseSettings
from yamm.shared.logging import configure_logging

config = context.config
load_models()
target_metadata = Base.metadata


def database_url() -> str:
    """Resolve the database URL for this migration run."""
    if url := config.attributes.get("database_url"):
        return url
    path = Path(os.environ.get("YAMM_CONFIG", "config/yamm.conf"))
    return DatabaseSettings.from_config(load_config(path).get("Database", {})).url


def run_migrations_offline() -> None:
    """Emit SQL to stdout instead of executing it (``alembic upgrade --sql``)."""
    context.configure(
        url=database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    """Run migrations on a synchronous connection."""
    context.configure(connection=connection, target_metadata=target_metadata)
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    """Create an async engine and run migrations through it."""
    engine = create_async_engine(database_url(), poolclass=pool.NullPool)
    async with engine.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await engine.dispose()


if not logging.getLogger().handlers:
    configure_logging("INFO")

if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_async_migrations())
