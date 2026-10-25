"""Move prompt sidecars whose image is gone into the trash folder; forget vanished ones.

Only sidecars without any image of their name next to them (in an export set: in the
whole set) go; a sidecar whose image is merely not in the catalog, or whose folder
cannot be read, stays. The reason is checked again on disk right before moving.
"""

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.prompt_manager.importer import UnlinkedReason, explain_unlinked
from yamm.apps.prompt_manager.models import Prompt
from yamm.apps.prompt_manager.queries import UnlinkedPrompt, unlinked_prompts
from yamm.shared.logging import get_logger
from yamm.shared.media import move_group_to_trash

log = get_logger(__name__)

#: unlinked prompts examined at most per request
MAX_PROMPTS = 100_000


@dataclass(slots=True)
class OrphanReport:
    """Outcome of moving the sidecars without image."""

    #: sidecars without image (found, or moved unless a dry run)
    orphans: int = 0
    #: source → target of the moved files
    moved: dict[str, str] = field(default_factory=dict)
    #: sidecars already gone from disk (only their prompt rows were dropped)
    vanished: int = 0
    #: path → error; these stay
    failed: dict[str, str] = field(default_factory=dict)
    #: unlinked prompts kept (image not in the catalog, folder not readable)
    kept: int = 0


def _vanished(rows: Sequence[tuple[int, str]]) -> list[int]:
    """Ids of prompts whose file is gone while its folder is there (blocking)."""
    folders: dict[Path, bool] = {}
    gone = []
    for prompt_id, source in rows:
        path = Path(source)
        if path.parent not in folders:
            folders[path.parent] = path.parent.is_dir()
        if folders[path.parent] and not path.is_file():
            gone.append(prompt_id)
    return gone


async def forget_vanished(session: AsyncSession) -> int:
    """Delete the prompts whose sidecar was deleted on disk; return how many (commits).

    A prompt whose folder cannot be reached (a drive not connected, a folder not
    mounted) stays: its file is probably fine.
    """
    rows = [(i, p) for i, p in await session.execute(select(Prompt.id, Prompt.source_path))]
    gone = await asyncio.to_thread(_vanished, rows)
    for start in range(0, len(gone), 10_000):
        await session.execute(delete(Prompt).where(Prompt.id.in_(gone[start : start + 10_000])))
    await session.commit()
    if gone:
        log.info("forgot %d prompts whose sidecar is gone", len(gone))
    return len(gone)


async def _orphans(
    session: AsyncSession, ids: Sequence[int] | None
) -> tuple[list[UnlinkedPrompt], int]:
    """Return the unlinked prompts without image file and the number of the others."""
    _, prompts = await unlinked_prompts(session, limit=MAX_PROMPTS, offset=0)
    if ids is not None:
        wanted = set(ids)
        prompts = [p for p in prompts if p.id in wanted]
    reasons = await asyncio.to_thread(explain_unlinked, prompts)
    orphans = [
        p for p, (r, _) in zip(prompts, reasons, strict=True) if r == UnlinkedReason.NO_IMAGE
    ]
    return orphans, len(prompts) - len(orphans)


async def trash_orphans(
    session: AsyncSession,
    trash_dir: Path,
    *,
    ids: Sequence[int] | None = None,
    dry_run: bool = False,
) -> OrphanReport:
    """Move the sidecars of unlinked prompts without image into ``trash_dir``.

    ``ids`` limits it to these prompts (default: all unlinked ones); ``dry_run`` only
    counts. The prompt rows of moved (or already vanished) files are deleted.
    """
    orphans, kept = await _orphans(session, ids)
    report = OrphanReport(orphans=len(orphans), kept=kept)
    if dry_run or not orphans:
        return report
    done: list[int] = []

    def move_all() -> None:
        for prompt in orphans:
            path = Path(prompt.source_path)
            if not path.is_file():
                report.vanished += 1
                done.append(prompt.id)
                continue
            try:
                moved = move_group_to_trash([path], trash_dir)
            except OSError as exc:
                report.failed[prompt.source_path] = str(exc)
                log.warning("cannot move %s to the trash: %s", path, exc)
                continue
            report.moved |= {str(s): str(t) for s, t in moved.items()}
            done.append(prompt.id)

    await asyncio.to_thread(move_all)
    await session.execute(delete(Prompt).where(Prompt.id.in_(done)))
    await session.commit()
    log.info(
        "moved %d prompt sidecars without image to %s (%d already gone, %d failed)",
        len(report.moved),
        trash_dir,
        report.vanished,
        len(report.failed),
    )
    return report
