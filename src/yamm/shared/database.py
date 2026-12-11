"""Central async database engine and session factory (PostgreSQL + pgvector)."""

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any, Self

from sqlalchemy import CursorResult, Result, Select, Table
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from yamm.shared.config import as_bool

#: a ``SELECT`` of any columns (queries handed between functions and refined there)
type AnySelect = Select[*tuple[Any, ...]]


class Base(DeclarativeBase):
    """Declarative base class for all YAMM ORM models."""


@dataclass(frozen=True, slots=True)
class DatabaseSettings:
    """Connection settings for the PostgreSQL database."""

    url: str = "postgresql+asyncpg://yamm:yamm@localhost:5432/yamm"
    echo: bool = False
    pool_size: int = 5

    @classmethod
    def from_config(cls, section: dict[str, Any]) -> Self:
        """Build settings from a ``<Database>`` config section (``Url``, ``Echo``, ``PoolSize``)."""
        defaults = cls()
        return cls(
            url=str(section.get("Url", defaults.url)),
            echo=as_bool(section.get("Echo"), defaults.echo),
            pool_size=int(section.get("PoolSize", defaults.pool_size)),
        )


def create_engine(settings: DatabaseSettings) -> AsyncEngine:
    """Create an async SQLAlchemy engine from ``settings``."""
    return create_async_engine(settings.url, echo=settings.echo, pool_size=settings.pool_size)


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """Create a session factory bound to ``engine``."""
    return async_sessionmaker(engine, expire_on_commit=False)


async def session_scope(
    factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[AsyncSession]:
    """Yield a session that commits on success and rolls back on error.

    Suitable as a FastAPI dependency.
    """
    async with factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


def affected_rows(result: Result[Any]) -> int:
    """Return how many rows an ``UPDATE``, ``DELETE`` or ``INSERT`` changed (0 if unknown).

    ``Session.execute`` is typed to return ``Result``; for these statements it is a
    ``CursorResult``, which alone carries ``rowcount``.
    """
    return (result.rowcount or 0) if isinstance(result, CursorResult) else 0


def table_of(model: type[Base]) -> Table:
    """Return the ``Table`` of a mapped class (``__table__`` is typed as ``FromClause``)."""
    table = model.__table__
    if not isinstance(table, Table):
        raise TypeError(f"{model.__name__} is not mapped to a table")
    return table
