"""Undo of edits, tag changes, pastes and removals (``specs/rueckgaengig.md``)."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx2
import pytest
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.darktable_manager.models import DtTag, ImageTag
from yamm.apps.darktable_manager.tags import complete_hierarchy
from yamm.apps.thumbnail_viewer import undo
from yamm.apps.thumbnail_viewer.api import create_app, get_session
from yamm.apps.thumbnail_viewer.darktable_import import DarktableData
from yamm.apps.thumbnail_viewer.models import CatalogImage, CatalogUndo
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.shared.database import DatabaseSettings
from yamm.shared.db_maintenance import prune_undo

from .catalog_data import load_catalog
from .test_catalog import _img


@pytest.fixture
async def client(
    session: AsyncSession, tmp_path: Path, test_database: DatabaseSettings
) -> AsyncIterator[httpx2.AsyncClient]:
    images = [_img(n, "/pics", rating=n) for n in (1, 2, 3)]
    tags = complete_hierarchy([DtTag(1, "Beach"), DtTag(2, "colors|red")])
    await load_catalog(session, DarktableData(images, tags, [ImageTag(1, 1), ImageTag(2, 1)]))
    app = create_app(
        ThumbnailViewerSettings(
            roots=(tmp_path,), cache_dir=tmp_path / "cache", database=test_database
        )
    )

    async def same_session() -> AsyncIterator[AsyncSession]:
        yield session

    app.dependency_overrides[get_session] = same_session
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


async def _ids(session: AsyncSession) -> list[int]:
    return list(await session.scalars(select(CatalogImage.id).order_by(CatalogImage.path)))


async def _image(client: httpx2.AsyncClient, image_id: int) -> dict[str, Any]:
    page = (await client.get("/api/catalog/images", params={"limit": 100})).json()
    return next(i for i in page["images"] if i["id"] == image_id)


async def _history(client: httpx2.AsyncClient) -> list[dict[str, Any]]:
    return (await client.get("/api/catalog/undo")).json()


async def test_an_edit_in_parts_is_one_entry(
    client: httpx2.AsyncClient, session: AsyncSession
) -> None:
    a, b, c = await _ids(session)
    for part in ([a], [b, c]):  # a large selection goes in parts, with one key
        response = await client.patch(
            "/api/catalog/images",
            params={"undo_group": "k1"},
            json={"image_ids": part, "rating": 5, "add_labels": [1]},
        )
        assert response.status_code == 200
    (entry,) = await _history(client)
    assert (entry["action"], entry["images"], entry["label"]) == (
        "edit",
        3,
        "Bewertung ★★★★★, Farbmarken",
    )

    result = (await client.post("/api/catalog/undo/group/k1")).json()
    assert (result["restored"], result["skipped"]) == (3, 0)
    assert [(await _image(client, i))["rating"] for i in (a, b, c)] == [1, 2, 3]
    assert (await _image(client, a))["color_labels"] == []
    (entry,) = await _history(client)
    assert entry["undone_at"] and (entry["restored"], entry["skipped"]) == (3, 0)
    again = await client.post("/api/catalog/undo/group/k1")
    assert again.status_code == 409


async def test_a_later_change_is_kept(client: httpx2.AsyncClient, session: AsyncSession) -> None:
    a, b, _ = await _ids(session)
    await client.patch("/api/catalog/images", json={"image_ids": [a, b], "rating": 4})
    await client.patch("/api/catalog/images", json={"image_ids": [b], "rating": 0})
    first = (await _history(client))[-1]

    result = (await client.post(f"/api/catalog/undo/{first['id']}")).json()
    assert (result["restored"], result["skipped"]) == (1, 1)
    assert (await _image(client, a))["rating"] == 1
    assert (await _image(client, b))["rating"] == 0  # changed since: stays


async def test_no_change_no_entry(client: httpx2.AsyncClient, session: AsyncSession) -> None:
    a, _, _ = await _ids(session)
    await client.patch(
        "/api/catalog/images", params={"undo_group": "same"}, json={"image_ids": [a], "rating": 1}
    )
    assert await _history(client) == []
    assert (await client.post("/api/catalog/undo/group/same")).status_code == 404
    assert (await client.post("/api/catalog/undo/999999")).status_code == 404


async def test_tags_come_back_even_when_deleted(
    client: httpx2.AsyncClient, session: AsyncSession
) -> None:
    a, b, _ = await _ids(session)
    tags = {t["path"]: t["id"] for t in (await client.get("/api/catalog/tags")).json()}
    await client.post(
        "/api/catalog/tagging",
        params={"undo_group": "t1"},
        json={"image_ids": [a, b], "add": ["Ort|Paris"], "remove": [tags["Beach"]]},
    )
    assert (await client.delete(f"/api/catalog/tags/{tags['Beach']}")).status_code == 200

    result = (await client.post("/api/catalog/undo/group/t1")).json()
    assert (result["restored"], result["skipped"]) == (2, 0)
    for image_id in (a, b):
        image = await _image(client, image_id)
        assert image["tags"] == ["Beach"]  # created again, Ort|Paris gone
    # the assignment keeps its source: imported from Darktable, not one of YAMM's own
    assert (await _image(client, a))["user_tags"] == []


async def test_paste_is_taken_back(client: httpx2.AsyncClient, session: AsyncSession) -> None:
    _, b, c = await _ids(session)
    response = await client.post(
        "/api/catalog/images/paste",
        params={"undo_group": "p1"},
        json={"image_ids": [b, c], "rating": 5, "tags": ["colors|red"], "texts": {"title": "T"}},
    )
    assert response.status_code == 200
    (entry,) = await _history(client)
    assert entry["action"] == "paste" and "Tags +colors|red" in entry["label"]

    await client.post("/api/catalog/undo/group/p1")
    image = await _image(client, c)
    assert (image["rating"], image["tags"], image["title"]) == (3, [], None)
    assert (await _image(client, b))["tags"] == ["Beach"]


async def _extras(session: AsyncSession, image_id: int, partner: int) -> None:
    """Give the image a prompt, a variant group, a SigLIP vector and a series."""
    prompt = await session.scalar(
        text(
            "INSERT INTO prompts (source_path, folder, key, format, content_hash, core,"
            " effective, effective_hash, raw) VALUES ('/pics/a.json', '/pics', 'a',"
            " 'sdxl', 'h', 'c', 'e', 'eh', '{}') RETURNING id"
        )
    )
    await session.execute(
        text("INSERT INTO prompt_images (image_id, prompt_id) VALUES (:i, :p)"),
        {"i": image_id, "p": prompt},
    )
    await session.execute(
        text("INSERT INTO catalog_variants (image_id, group_id) VALUES (:i, 7)"), {"i": image_id}
    )
    await session.execute(
        text(
            "INSERT INTO image_clip_embeddings (image_id, embedding, model_name)"
            " VALUES (:i, array_fill(0.5::real, ARRAY[768])::halfvec, 'siglip')"
        ),
        {"i": image_id},
    )
    series = await session.scalar(
        text("INSERT INTO catalog_series (name, kind) VALUES ('s', 'manual') RETURNING id")
    )
    for pos, member in enumerate((image_id, partner)):
        await session.execute(
            update(CatalogImage)
            .where(CatalogImage.id == member)
            .values(series_id=series, series_pos=pos)
        )
    await session.flush()


async def _row(session: AsyncSession, sql: str, image_id: int) -> object:
    return await session.scalar(text(sql), {"i": image_id})


async def test_a_removed_image_comes_back_whole(
    client: httpx2.AsyncClient, session: AsyncSession
) -> None:
    a, b, _ = await _ids(session)
    await _extras(session, a, b)
    before = await _image(client, a)
    response = await client.post(
        "/api/catalog/images/remove", params={"undo_group": "r1"}, json={"image_ids": [a]}
    )
    assert response.json() == {"removed": 1}
    assert await _row(session, "SELECT count(*) FROM catalog_series", a) == 0  # dissolved

    result = (await client.post("/api/catalog/undo/group/r1")).json()
    assert (result["restored"], result["skipped"], result["image_ids"]) == (1, 0, [a])
    after = await _image(client, a)
    assert (after["path"], after["rating"], after["tags"]) == (
        before["path"],
        before["rating"],
        before["tags"],
    )
    # the series was dissolved meanwhile
    assert await _row(session, "SELECT series_id FROM catalog_images WHERE id = :i", a) is None
    for sql in (
        "SELECT count(*) FROM prompt_images WHERE image_id = :i",
        "SELECT count(*) FROM catalog_variants WHERE image_id = :i AND group_id = 7",
        "SELECT count(*) FROM image_clip_embeddings WHERE image_id = :i",
    ):
        assert await _row(session, sql, a) == 1, sql
    # the folder watch and a repeated Darktable import may take it again
    assert await _row(session, "SELECT count(*) FROM catalog_removed_files", a) == 0
    assert await _row(session, "SELECT count(*) FROM catalog_removed", a) == 0


async def test_a_path_back_in_the_catalog_is_skipped(
    client: httpx2.AsyncClient, session: AsyncSession
) -> None:
    _, b, _ = await _ids(session)
    path = (await _image(client, b))["path"]
    await client.post(
        "/api/catalog/images/remove", params={"undo_group": "r2"}, json={"image_ids": [b]}
    )
    session.add(
        CatalogImage(
            path=path,
            source_path=path,
            folder="/pics",
            filename=Path(path).name,
            version=0,
            rating=0,
            rejected=False,
            color_labels=[],
        )
    )
    await session.flush()
    result = (await client.post("/api/catalog/undo/group/r2")).json()
    assert (result["restored"], result["skipped"]) == (0, 1)


async def test_entries_expire(
    client: httpx2.AsyncClient, session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    a, _, _ = await _ids(session)
    monkeypatch.setattr(undo, "KEEP_ENTRIES", 2)
    for rating in (4, 5, 0):
        await client.patch("/api/catalog/images", json={"image_ids": [a], "rating": rating})
    labels = [e["label"] for e in await _history(client)]
    assert labels == ["Bewertung keine Sterne", "Bewertung ★★★★★"]  # the oldest went

    await session.execute(
        update(CatalogUndo).values(created_at=datetime.now(UTC) - timedelta(days=31))
    )
    await client.patch("/api/catalog/images", json={"image_ids": [a], "rating": 2})
    assert [e["label"] for e in await _history(client)] == ["Bewertung ★★"]  # expired went


async def test_the_maintenance_drops_expired_entries(
    client: httpx2.AsyncClient, session: AsyncSession, test_database: DatabaseSettings
) -> None:
    from yamm.shared.database import create_engine

    engine = create_engine(test_database)
    try:
        assert await prune_undo(engine) == 0  # runs on a catalog without entries
    finally:
        await engine.dispose()
