"""Recording upscale results (rolled back after each test)."""

from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.upscaler import ItemStatus, UpscaleCommand, UpscaleItem
from yamm.apps.upscaler.store import existing, record_upscales, upscales_of


def _item(src: str, out: Path, status: ItemStatus = ItemStatus.DONE, scale: int = 4) -> UpscaleItem:
    return UpscaleItem(UpscaleCommand(Path(src), out, model="m", scale=scale), status=status)


async def test_record_and_lookup(session: AsyncSession, tmp_path: Path) -> None:
    first, second = tmp_path / "a_x4.png", tmp_path / "a_x2.png"
    first.touch()
    second.touch()
    items = [
        _item("/src/a.jpg", first),
        _item("/src/a.jpg", second, scale=2),
        _item("/src/b.jpg", tmp_path / "b_x4.png", ItemStatus.FAILED),
    ]
    assert await record_upscales(session, items) == 2
    # upscaling to the same output again replaces the row
    assert await record_upscales(session, [_item("/src/a.jpg", first)]) == 1

    found = await upscales_of(session, ["/src/a.jpg", "/src/b.jpg"])
    assert list(found) == ["/src/a.jpg"]
    assert sorted(r.scale for r in found["/src/a.jpg"]) == [2, 4]

    second.unlink()
    assert [r.output_path for r in existing(found)["/src/a.jpg"]] == [str(first)]
    first.unlink()
    assert existing(found) == {}
