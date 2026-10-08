"""``yamm-analyse`` against its own throw-away database (never ``yamm_test`` or ``yamm``)."""

from pathlib import Path

import pytest
from PIL import Image
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from tests.db import recreate_database, run_async, with_database
from tests.fakes import FakeCNN
from yamm.apps.duplicate_finder import cli
from yamm.apps.duplicate_finder.models import ImageEmbedding
from yamm.apps.thumbnail_viewer.darktable_import import DarktableData
from yamm.shared.database import DatabaseSettings, create_engine

from .catalog_data import load_catalog
from .test_catalog import _img

pytest.importorskip("numpy")

ANALYSE_DB = "yamm_analyse_test"


async def _fill(db: DatabaseSettings, pics: Path) -> None:
    images = []
    for dt_id, name in enumerate(["a1.jpg", "b1.jpg", "gone.jpg"], start=1):
        img = _img(dt_id, str(pics))
        images.append(img.__class__(**{
            **{f: getattr(img, f) for f in img.__slots__},
            "filename": name,
            "local_path": pics / name,
        }))  # fmt: skip
    engine = create_engine(db)
    try:
        async with AsyncSession(engine) as session:
            await load_catalog(session, DarktableData(images, [], []))
            await session.commit()
    finally:
        await engine.dispose()


async def _embeddings(db: DatabaseSettings) -> int:
    engine = create_engine(db)
    try:
        async with engine.connect() as conn:
            return await conn.scalar(select(func.count()).select_from(ImageEmbedding)) or 0
    finally:
        await engine.dispose()


def test_analyse_command(
    test_database: DatabaseSettings,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture,
) -> None:
    db = run_async(recreate_database(with_database(test_database.url, ANALYSE_DB)))
    pics = tmp_path / "pics"
    pics.mkdir()
    for name in ("a1.jpg", "b1.jpg"):
        Image.new("RGB", (8, 8)).save(pics / name)
    run_async(_fill(db, pics))
    conf = tmp_path / "yamm.conf"
    conf.write_text(f"<Database>\n    Url {db.url}\n</Database>\n")
    monkeypatch.setattr(cli, "default_cnn_factory", FakeCNN)
    monkeypatch.setattr(cli, "ml_installed", lambda: True)

    cli.main(["-c", str(conf)])
    assert "3 Katalogbilder" not in (out := capsys.readouterr().out)  # gone.jpg is skipped
    assert "2 Katalogbilder: 2 neu analysiert, 0 waren schon analysiert" in out
    assert run_async(_embeddings(db)) == 2

    cli.main(["-c", str(conf)])
    out = capsys.readouterr().out
    assert "0 neu analysiert, 2 waren schon analysiert" in out
    assert "ResNet-50" not in out  # nothing to encode: the model is not loaded

    monkeypatch.setattr(cli, "ml_installed", lambda: False)
    with pytest.raises(SystemExit, match="uv sync --extra ml"):
        cli.main(["-c", str(conf)])
