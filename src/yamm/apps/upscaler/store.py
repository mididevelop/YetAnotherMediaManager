"""Persist finished upscales so viewers can mark source images and link the results."""

from collections import defaultdict
from collections.abc import Iterable, Sequence
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.upscaler.batch import ItemStatus, UpscaleItem
from yamm.apps.upscaler.models import UpscaleResult


async def record_upscales(session: AsyncSession, items: Iterable[UpscaleItem]) -> int:
    """Store the finished ``items`` (an output upscaled again replaces its row)."""
    rows = [
        {
            "source_path": str(item.input_path),
            "output_path": str(item.output_path),
            "model": item.command.model,
            "scale": item.command.scale,
        }
        for item in items
        if item.status is ItemStatus.DONE
    ]
    await _upsert(session, rows)
    return len(rows)


async def record_upscale(
    session: AsyncSession, source: Path, output: Path, model: str, scale: int
) -> None:
    """Store one finished upscale (e.g. of a video); an output done again replaces its row."""
    await _upsert(
        session,
        [{"source_path": str(source), "output_path": str(output), "model": model, "scale": scale}],
    )


async def _upsert(session: AsyncSession, rows: list[dict[str, object]]) -> None:
    if rows:
        stmt = insert(UpscaleResult)
        await session.execute(
            stmt.on_conflict_do_update(
                index_elements=[UpscaleResult.output_path],
                set_={
                    "source_path": stmt.excluded.source_path,
                    "model": stmt.excluded.model,
                    "scale": stmt.excluded.scale,
                    "created_at": func.now(),
                },
            ),
            rows,
        )


async def upscales_of(
    session: AsyncSession, sources: Sequence[str]
) -> dict[str, list[UpscaleResult]]:
    """Return the recorded results per source path, newest first."""
    if not sources:
        return {}
    rows = await session.scalars(
        select(UpscaleResult)
        .where(UpscaleResult.source_path.in_(set(sources)))
        .order_by(UpscaleResult.created_at.desc(), UpscaleResult.id.desc())
    )
    result: dict[str, list[UpscaleResult]] = defaultdict(list)
    for row in rows:
        result[row.source_path].append(row)
    return dict(result)


def existing(results: dict[str, list[UpscaleResult]]) -> dict[str, list[UpscaleResult]]:
    """Drop results whose output file is gone (blocking: touches the file system)."""
    kept = {
        source: [r for r in rows if Path(r.output_path).is_file()]
        for source, rows in results.items()
    }
    return {source: rows for source, rows in kept.items() if rows}
