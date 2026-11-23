"""Throw-away databases for tests: never the real ``yamm`` database."""

import asyncio
from collections.abc import Coroutine
from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import make_url, text
from sqlalchemy.ext.asyncio import create_async_engine

from yamm.initdb import create_schema
from yamm.shared.database import DatabaseSettings

#: only databases with one of these name suffixes may be dropped
DISPOSABLE_SUFFIXES = ("_test", "_e2e")


def with_database(url: str, name: str) -> str:
    """Return ``url`` pointing at database ``name`` (same server and credentials)."""
    return make_url(url).set(database=name).render_as_string(hide_password=False)


def run_async[T](coro: Coroutine[object, object, T]) -> T:
    """Run ``coro`` to completion in a fresh thread.

    Works inside running event loops too (pytest-asyncio, Playwright's sync API).
    """
    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()


async def recreate_database(url: str) -> DatabaseSettings:
    """Drop and recreate the database of ``url``, then migrate it to ``head``.

    Refuses names without a disposable suffix, so a misconfigured URL can never wipe
    real data.
    """
    target = make_url(url)
    name = target.database or ""
    if not name.endswith(DISPOSABLE_SUFFIXES):
        raise ValueError(f"refusing to recreate {name!r}: name must end with {DISPOSABLE_SUFFIXES}")
    admin = create_async_engine(target.set(database="postgres"), isolation_level="AUTOCOMMIT")
    try:
        async with admin.connect() as conn:
            await conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
            await conn.execute(text(f'CREATE DATABASE "{name}"'))
    finally:
        await admin.dispose()
    settings = DatabaseSettings(url=url)
    await create_schema(settings)
    return settings


async def disposable_databases(url: str) -> set[str]:
    """Return the databases with a disposable suffix on the server of ``url``."""
    admin = create_async_engine(make_url(url).set(database="postgres"))
    try:
        async with admin.connect() as conn:
            names = (await conn.execute(text("SELECT datname FROM pg_database"))).scalars()
            return {name for name in names if name.endswith(DISPOSABLE_SUFFIXES)}
    finally:
        await admin.dispose()


async def drop_databases(url: str, names: set[str]) -> None:
    """Drop the databases ``names`` on the server of ``url`` (disposable names only)."""
    refused = {name for name in names if not name.endswith(DISPOSABLE_SUFFIXES)}
    if refused:
        raise ValueError(f"refusing to drop {sorted(refused)}: not disposable")
    admin = create_async_engine(
        make_url(url).set(database="postgres"), isolation_level="AUTOCOMMIT"
    )
    try:
        async with admin.connect() as conn:
            for name in sorted(names):
                await conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
    finally:
        await admin.dispose()


#: settings for apps under test that never touch the database (engines connect lazily)
UNUSED_DATABASE = DatabaseSettings(url=with_database(DatabaseSettings().url, "yamm_test"))
