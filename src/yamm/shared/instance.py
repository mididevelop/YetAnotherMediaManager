"""One YAMM server per database: a PostgreSQL advisory lock held while the server runs.

Two servers on the same database (e.g. the container and ``uv run yamm-thumbnails``)
would both resume interrupted jobs and run them twice. The server takes a session-level
advisory lock on a connection of its own at startup and keeps it until shutdown; a second
server fails to start with a message naming the holder. The lock vanishes with the
holder's connection, so a crashed server never blocks the next start.
"""

import os
import socket
from dataclasses import dataclass, field

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from yamm.shared.logging import get_logger

log = get_logger(__name__)

#: advisory lock key of the YAMM server ("YAMM" in ASCII)
LOCK_KEY = 0x59414D4D
APP_NAME_PREFIX = "yamm-server"


class InstanceLockedError(RuntimeError):
    """Another YAMM server already uses the database."""


def describe_self() -> str:
    """Return how this process shows up as lock holder (host name and pid)."""
    return f"{APP_NAME_PREFIX} {socket.gethostname()} pid {os.getpid()}"


async def lock_holder(engine: AsyncEngine) -> str | None:
    """Describe the server holding the lock (``None``: free), e.g. for ``yamm-restore``."""
    async with engine.connect() as conn:
        row = (
            await conn.execute(
                text(
                    "SELECT a.application_name, a.client_addr::text, a.backend_start"
                    " FROM pg_locks l JOIN pg_stat_activity a ON a.pid = l.pid"
                    " WHERE l.locktype = 'advisory' AND l.granted"
                    " AND l.classid = 0 AND l.objid = :key AND l.database = ("
                    "  SELECT oid FROM pg_database WHERE datname = current_database())"
                ),
                {"key": LOCK_KEY},
            )
        ).first()
    if row is None:
        return None
    name, address, since = row
    origin = f" from {address}" if address else ""
    return f"{name or 'unknown client'}{origin}, running since {since:%Y-%m-%d %H:%M}"


@dataclass(slots=True)
class InstanceLock:
    """The server's lock; :meth:`acquire` at startup, :meth:`release` at shutdown."""

    engine: AsyncEngine
    _conn: AsyncConnection | None = field(default=None, init=False)

    async def acquire(self) -> None:
        """Take the lock or raise :class:`InstanceLockedError` naming the holder."""
        conn = await self.engine.connect()
        try:
            # autocommit: the connection must not sit "idle in transaction" for days
            conn = await conn.execution_options(isolation_level="AUTOCOMMIT")
            await conn.execute(
                text("SELECT set_config('application_name', :name, false)"),
                {"name": describe_self()},
            )
            got = await conn.scalar(text("SELECT pg_try_advisory_lock(:key)"), {"key": LOCK_KEY})
        except BaseException:
            await conn.close()
            raise
        if not got:
            await conn.close()
            holder = await lock_holder(self.engine) or "another YAMM server"
            database = self.engine.url.database
            raise InstanceLockedError(
                f"database {database!r} is already used by {holder}; stop that server first "
                "(container: docker compose --profile app stop yamm)"
            )
        self._conn = conn
        log.info("instance lock taken on database %r", self.engine.url.database)

    async def release(self) -> None:
        """Give the lock back (closing the connection would release it as well)."""
        if self._conn is None:
            return
        conn, self._conn = self._conn, None
        try:
            await conn.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": LOCK_KEY})
        finally:
            await conn.close()
