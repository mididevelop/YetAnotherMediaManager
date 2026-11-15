"""PostgreSQL persistence of background jobs (table ``jobs``)."""

from collections.abc import Iterable
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, Index, String, Text, delete, select
from sqlalchemy.dialects.postgresql import JSONB, insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import Mapped, mapped_column

from yamm.shared.database import Base
from yamm.shared.jobs import ACTIVE, Job, JobStatus, jsonable


class JobRecord(Base):
    """A stored job; ``progress`` and ``result`` are JSON snapshots."""

    __tablename__ = "jobs"
    __table_args__ = (Index("ix_jobs_app_kind_created", "app", "kind", "created_at"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    app: Mapped[str] = mapped_column(String(64))
    kind: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16))
    params: Mapped[dict[str, Any]] = mapped_column(JSONB)
    progress: Mapped[Any] = mapped_column(JSONB, nullable=True)
    result: Mapped[Any] = mapped_column(JSONB, nullable=True)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SqlJobStore:
    """Store the jobs of one application (``app``) in PostgreSQL."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession], app: str) -> None:
        """Use ``session_factory`` for short transactions of their own."""
        self._session_factory = session_factory
        self.app = app

    async def save(self, job: Job) -> None:
        """Insert or update ``job``."""
        progress, result = job.snapshot()
        row = {
            "id": job.id,
            "app": self.app,
            "kind": job.kind,
            "status": job.status.value,
            "params": jsonable(job.params),
            "progress": progress,
            "result": result,
            "error": job.error,
            "created_at": job.created_at,
            "started_at": job.started_at,
            "finished_at": job.finished_at,
        }
        stmt = insert(JobRecord).values(row)
        stmt = stmt.on_conflict_do_update(
            index_elements=[JobRecord.id],
            set_={k: stmt.excluded[k] for k in row if k not in {"id", "app", "created_at"}},
        )
        async with self._session_factory() as session:
            await session.execute(stmt)
            await session.commit()

    async def load(self, kinds: Iterable[str], limit: int) -> list[Job]:
        """Return the newest ``limit`` jobs of ``kinds``, oldest first."""
        async with self._session_factory() as session:
            rows = await session.scalars(
                select(JobRecord)
                .where(JobRecord.app == self.app, JobRecord.kind.in_(list(kinds)))
                .order_by(JobRecord.created_at.desc())
                .limit(limit)
            )
            records = list(rows)
        return [
            Job(
                kind=r.kind,
                params=r.params,
                id=r.id,
                status=JobStatus(r.status),
                created_at=r.created_at,
                started_at=r.started_at,
                finished_at=r.finished_at,
                error=r.error,
                result=r.result,
                progress=r.progress,
            )
            for r in reversed(records)
        ]

    async def delete(self, job_ids: Iterable[str]) -> None:
        """Remove the jobs ``job_ids`` (unknown ids are ignored)."""
        ids = list(job_ids)
        if not ids:
            return
        async with self._session_factory() as session:
            await session.execute(
                delete(JobRecord).where(JobRecord.app == self.app, JobRecord.id.in_(ids))
            )
            await session.commit()

    async def delete_finished(self, before: datetime | None = None) -> int:
        """Remove finished jobs (that finished before ``before``); return their number."""
        stmt = delete(JobRecord).where(
            JobRecord.app == self.app, JobRecord.status.not_in([s.value for s in ACTIVE])
        )
        if before is not None:
            stmt = stmt.where(JobRecord.finished_at < before)
        async with self._session_factory() as session:
            result = await session.execute(stmt)
            await session.commit()
        return int(getattr(result, "rowcount", 0) or 0)
