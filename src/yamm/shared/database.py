"""Central async database engine and session factory (PostgreSQL + pgvector)."""

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any, Self

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from yamm.shared.config import as_bool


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
