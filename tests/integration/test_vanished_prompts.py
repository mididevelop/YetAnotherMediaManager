"""Prompts whose sidecar was deleted on disk are forgotten by the catalog check."""

from pathlib import Path

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.prompt_manager.cleanup import forget_vanished
from yamm.apps.prompt_manager.models import Prompt


def _prompt(path: Path) -> Prompt:
    key = path.stem
    return Prompt(
        source_path=str(path),
        folder=str(path.parent),
        key=key,
        format="tornado",
        content_hash=key,
        core=key,
        effective=key,
        effective_hash=key,
        raw={},
    )


async def test_forget_vanished_keeps_unreachable_folders(
    session: AsyncSession, tmp_path: Path
) -> None:
    await session.execute(delete(Prompt))
    kept = tmp_path / "kept.json"
    kept.write_text("{}")
    deleted = tmp_path / "deleted.json"  # its folder is there, the file is gone
    unreachable = tmp_path / "not-mounted" / "x.json"  # the whole folder is gone
    session.add_all([_prompt(kept), _prompt(deleted), _prompt(unreachable)])
    await session.flush()

    assert await forget_vanished(session) == 1
    left = set(await session.scalars(select(Prompt.source_path)))
    assert left == {str(kept), str(unreachable)}
