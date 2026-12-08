"""Series of nearly equal images: stacks, detection, Darktable groups and the API."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx2
import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.darktable_manager.models import CameraData, DtImage
from yamm.apps.prompt_manager.models import Prompt, PromptImage
from yamm.apps.thumbnail_viewer.api import create_app, get_session
from yamm.apps.thumbnail_viewer.catalog import (
    ImageFilter,
    RatingOp,
    SortOrder,
    image_paths,
    search_images,
)
from yamm.apps.thumbnail_viewer.darktable_import import DarktableData
from yamm.apps.thumbnail_viewer.models import CatalogImage, CatalogSeries
from yamm.apps.thumbnail_viewer.removal import remove_images
from yamm.apps.thumbnail_viewer.series import (
    DetectOptions,
    SeriesError,
    add_to_series,
    apply_proposals,
    create_series,
    detect_series,
    dissolve_many,
    expand_stacks,
    leave_series,
    list_series,
    merge_series,
    move_in_series,
    repair_series,
    series_from_folder,
    series_issue_counts,
    split_series,
)
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.apps.thumbnail_viewer.tagging import assign_tags
from yamm.shared.database import DatabaseSettings

from .catalog_data import load_catalog
from .test_catalog import _img

START = datetime(2026, 10, 11, 14, 0, 0)
NO_LOOK = DetectOptions(max_distance=None)


def _burst(dt_id: int, seconds: float, **kw: object) -> DtImage:
    return _img(
        dt_id,
        "/pics/burst",
        taken_at=START + timedelta(seconds=seconds),
        camera=CameraData(maker="Nikon", model="D7500"),
        **kw,
    )


IMAGES = [
    _burst(1, 0, rating=2),
    _burst(2, 0.5, rating=4),
    _burst(3, 1, rating=1),
    _burst(4, 60, rating=3),
    _burst(5, 61, rating=1, group_id=4),  # a Darktable group with image 4
]


@pytest.fixture
async def ids(session: AsyncSession) -> dict[int, int]:
    """Load the burst images; return Darktable id -> catalog id."""
    await load_catalog(session, DarktableData(IMAGES, [], []))
    rows = await session.execute(select(CatalogImage.darktable_id, CatalogImage.id))
    return {dt: cid for dt, cid in rows if dt is not None}


async def _shown(session: AsyncSession, **kw: object) -> list[int]:
    found = await search_images(session, ImageFilter(**kw), limit=50)  # type: ignore[arg-type]
    return [i.id for i in found.images]


async def test_darktable_groups_become_series(session: AsyncSession, ids: dict[int, int]) -> None:
    series = (await session.scalars(select(CatalogSeries))).one()
    assert (series.kind, series.name, series.cover_id) == (
        "darktable",
        "Darktable-Gruppe · img4.jpg",
        ids[4],
    )
    members = await session.scalars(
        select(CatalogImage.id).where(CatalogImage.series_id == series.id).order_by("series_pos")
    )
    assert list(members) == [ids[4], ids[5]]


async def test_stack_shows_the_cover_or_the_first_match(
    session: AsyncSession, ids: dict[int, int]
) -> None:
    series = await create_series(session, [ids[3], ids[1], ids[2]], cover_id=ids[2])
    assert series.name == "Serie · 11.10.2026 14:00:00"
    stacked = await _shown(session, stack_series=True)
    assert sorted(stacked) == sorted([ids[2], ids[4]])  # one per series, the cover
    # the cover does not match: the first matching image stands for the series
    assert await _shown(session, stack_series=True, min_rating=2, rating_op=RatingOp.EQ) == [ids[1]]
    # one series: all images in series order (by capture time), stacking ignored
    assert await _shown(session, stack_series=True, series_id=series.id) == [
        ids[1],
        ids[2],
        ids[3],
    ]
    paths = await image_paths(session, ImageFilter(stack_series=True))
    assert [p.name for p in paths] == ["img2.jpg", "img4.jpg"]
    # an excluded tag on the cover: the first other member stands for the series
    await assign_tags(session, [ids[2]], ["Raus"])
    excluded = await _shown(session, stack_series=True, exclude_tags=("Raus",))
    assert sorted(excluded) == sorted([ids[1], ids[4]])


async def test_removing_images_dissolves_too_small_series(
    session: AsyncSession, ids: dict[int, int]
) -> None:
    series_id = (await create_series(session, [ids[1], ids[2], ids[3]], cover_id=ids[1])).id
    await remove_images(session, [ids[1]])
    session.expire_all()
    refreshed = await session.get(CatalogSeries, series_id)
    assert refreshed is not None and refreshed.cover_id == ids[2]  # next one took over
    await leave_series(session, [ids[2]])
    session.expire_all()
    assert await session.get(CatalogSeries, series_id) is None
    assert (await session.get(CatalogImage, ids[3])).series_id is None  # type: ignore[union-attr]


async def test_new_series_takes_images_from_old_ones(
    session: AsyncSession, ids: dict[int, int]
) -> None:
    first = (await create_series(session, [ids[1], ids[2], ids[3]])).id
    await create_series(session, [ids[3], ids[4]])
    session.expire_all()
    members = await session.scalars(select(CatalogImage.id).where(CatalogImage.series_id == first))
    assert sorted(members) == [ids[1], ids[2]]


async def _rename(session: AsyncSession, ids: dict[int, int], names: dict[int, str]) -> None:
    for dt_id, name in names.items():
        await session.execute(
            update(CatalogImage).where(CatalogImage.id == ids[dt_id]).values(filename=name)
        )
    await session.commit()


NUMBERED = {1: "p20.jpg", 2: "p10.jpg", 3: "p01.jpg", 4: "p2.jpg", 5: "p0.jpg"}
NATURAL = ["p0.jpg", "p01.jpg", "p2.jpg", "p10.jpg", "p20.jpg"]


async def test_names_sort_naturally(session: AsyncSession, ids: dict[int, int]) -> None:
    await _rename(session, ids, NUMBERED)
    result = await search_images(session, ImageFilter(), order=SortOrder.NAME)
    assert [i.filename for i in result.images] == NATURAL
    series = await create_series(session, list(ids.values()))
    in_series = ImageFilter(series_id=series.id)
    by_name = await search_images(session, in_series, order=SortOrder.NAME)
    assert [i.filename for i in by_name.images] == NATURAL


async def test_series_of_a_folder(session: AsyncSession, ids: dict[int, int]) -> None:
    await _rename(session, ids, NUMBERED)
    made = await series_from_folder(session, "/pics/burst")
    assert len(made) == 1
    assert made[0].name == "burst"
    result = await search_images(session, ImageFilter(series_id=made[0].id))
    assert [i.filename for i in result.images] == NATURAL
    assert await series_from_folder(session, "/pics/nowhere") == []


async def test_detect_bursts_and_apply(session: AsyncSession, ids: dict[int, int]) -> None:
    found = await detect_series(session, ImageFilter(), NO_LOOK)
    # images 4 and 5 are in their Darktable series already
    assert found.images == 3
    (proposal,) = found.proposals
    assert (proposal.kind, proposal.image_ids, proposal.cover_id) == (
        "camera",
        [ids[1], ids[2], ids[3]],
        ids[2],
    )
    assert await apply_proposals(session, found.proposals) == 1
    assert (await detect_series(session, ImageFilter(), NO_LOOK)).proposals == []


async def test_detect_ai_batches_from_prompts(session: AsyncSession, ids: dict[int, int]) -> None:
    created = datetime(2026, 10, 11, 12, 0, tzinfo=UTC)
    for n, (dt_id, seed) in enumerate(((1, 7), (2, 8), (3, 9))):
        prompt = Prompt(
            source_path=f"/pics/burst/img{dt_id}.json",
            folder="/pics/burst",
            key=f"img{dt_id}",
            format="tornado",
            content_hash=str(dt_id),
            core="fox",
            effective="fox",
            effective_hash="fox",
            model="sdxl",
            seed=seed,
            width=1024,
            height=1024,
            generated_at=created + timedelta(minutes=n),
            raw={},
        )
        session.add(prompt)
        await session.flush()
        session.add(PromptImage(image_id=ids[dt_id], prompt_id=prompt.id))
    await session.flush()
    (proposal,) = (await detect_series(session, ImageFilter(), NO_LOOK)).proposals
    assert (proposal.kind, proposal.image_ids) == ("ai_batch", [ids[1], ids[2], ids[3]])
    assert proposal.name.endswith("Seed 7–9")


@pytest.fixture
async def client(
    session: AsyncSession, ids: dict[int, int], tmp_path: Path, test_database: DatabaseSettings
) -> AsyncIterator[httpx2.AsyncClient]:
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


async def test_series_api(client: httpx2.AsyncClient, ids: dict[int, int]) -> None:
    created = await client.post(
        "/api/catalog/series", json={"image_ids": [ids[1], ids[2]], "name": "Sprung"}
    )
    assert created.status_code == 201
    series = created.json()
    assert (series["name"], series["size"], series["kind"]) == ("Sprung", 2, "manual")

    page = (await client.get("/api/catalog/images", params={"stack": True})).json()
    assert page["total"] == 3  # image 3 alone, two stacks
    stack = next(i for i in page["images"] if i["id"] == ids[1])
    assert stack["series"] == {**series, "position": 0}

    changed = await client.patch(
        f"/api/catalog/series/{series['id']}", json={"cover_id": ids[2], "name": "Sprung 2"}
    )
    assert (changed.json()["cover_id"], changed.json()["name"]) == (ids[2], "Sprung 2")
    wrong = await client.patch(f"/api/catalog/series/{series['id']}", json={"cover_id": ids[3]})
    assert wrong.status_code == 422
    members = (await client.get("/api/catalog/images", params={"series": series["id"]})).json()
    assert [i["id"] for i in members["images"]] == [ids[1], ids[2]]

    assert (await client.delete(f"/api/catalog/series/{series['id']}")).json() == {"count": 2}
    assert (await client.get(f"/api/catalog/series/{series['id']}")).status_code == 404
    too_few = await client.post("/api/catalog/series", json={"image_ids": [ids[1], 999_999]})
    assert too_few.status_code == 422


async def test_detect_and_apply_api(client: httpx2.AsyncClient, ids: dict[int, int]) -> None:
    found = (
        await client.post("/api/catalog/series/detect", json={"check_look": False, "filter": {}})
    ).json()
    assert (found["images"], found["total"]) == (3, 1)
    assert found["proposals"][0]["image_ids"] == [ids[1], ids[2], ids[3]]
    body = {"check_look": False, "check_ai_gap": False, "min_images": 4, "filter": {}}
    none = (await client.post("/api/catalog/series/detect", json=body)).json()
    assert none["total"] == 0
    body["min_images"] = 1
    too_small = await client.post("/api/catalog/series/detect", json=body)
    assert too_small.status_code == 422
    applied = await client.post("/api/catalog/series/apply", json=found)
    assert applied.json() == {"count": 1}
    left = await client.post("/api/catalog/series/leave", json={"image_ids": [ids[1], ids[3]]})
    assert left.json() == {"count": 2}  # image 2 alone: the series is gone
    page = (await client.get("/api/catalog/images", params={"stack": True})).json()
    assert page["total"] == 4


async def _order(session: AsyncSession, series_id: int) -> list[int]:
    session.expire_all()
    rows = await session.scalars(
        select(CatalogImage.id)
        .where(CatalogImage.series_id == series_id)
        .order_by(CatalogImage.series_pos)
    )
    return list(rows)


async def test_add_to_series_keeps_name_and_cover(
    session: AsyncSession, ids: dict[int, int]
) -> None:
    sid = (await create_series(session, [ids[1], ids[2]], name="Alt", cover_id=ids[2])).id
    await create_series(session, [ids[3], ids[4]])
    info = await add_to_series(session, sid, [ids[3]])
    assert (info.name, info.cover_id, info.size) == ("Alt", ids[2], 3)
    assert await _order(session, sid) == [ids[1], ids[2], ids[3]]
    # image 4 stayed alone in its old series: that is dissolved
    assert (await session.get(CatalogImage, ids[4])).series_id is None  # type: ignore[union-attr]
    before = await add_to_series(session, sid, [ids[5]], before_id=ids[2])
    assert before.size == 4
    assert await _order(session, sid) == [ids[1], ids[5], ids[2], ids[3]]
    with pytest.raises(SeriesError):
        await add_to_series(session, sid, [ids[4]], before_id=ids[4])


async def test_merge_series_dissolves_the_absorbed(
    session: AsyncSession, ids: dict[int, int]
) -> None:
    target = (await create_series(session, [ids[1], ids[2]])).id
    other = (await create_series(session, [ids[3], ids[4], ids[5]])).id
    info = await add_to_series(session, target, merge_ids=[other, other, target])
    assert info.size == 5
    assert await _order(session, target) == [ids[1], ids[2], ids[3], ids[4], ids[5]]
    assert await session.get(CatalogSeries, other) is None
    with pytest.raises(SeriesError, match="unknown"):
        await add_to_series(session, target, merge_ids=[999_999])


async def test_move_in_series(session: AsyncSession, ids: dict[int, int]) -> None:
    sid = (await create_series(session, [ids[1], ids[2], ids[3], ids[4]], ordered=True)).id
    await move_in_series(session, sid, [ids[4], ids[2]], before_id=ids[1])
    assert await _order(session, sid) == [ids[2], ids[4], ids[1], ids[3]]
    await move_in_series(session, sid, [ids[2]])
    assert await _order(session, sid) == [ids[4], ids[1], ids[3], ids[2]]
    with pytest.raises(SeriesError):
        await move_in_series(session, sid, [ids[5]])
    with pytest.raises(SeriesError):
        await move_in_series(session, sid, [ids[1]], before_id=ids[1])


async def test_split_series(session: AsyncSession, ids: dict[int, int]) -> None:
    sid = (
        await create_series(
            session, [ids[1], ids[2], ids[3], ids[4]], ordered=True, cover_id=ids[3]
        )
    ).id
    new = await split_series(session, sid, ids[3], "Zweite Hälfte")
    assert (new.name, new.size, new.kind, new.cover_id) == ("Zweite Hälfte", 2, "manual", ids[3])
    assert await _order(session, sid) == [ids[1], ids[2]]
    assert (await session.get(CatalogSeries, sid)).cover_id in (ids[1], ids[2])  # type: ignore[union-attr]
    with pytest.raises(SeriesError):
        await split_series(session, sid, ids[1])  # the first image
    with pytest.raises(SeriesError):
        await split_series(session, sid, ids[4])  # not a member any more


async def test_expand_stacks(session: AsyncSession, ids: dict[int, int]) -> None:
    await create_series(session, [ids[1], ids[2], ids[3]], ordered=True)
    found = await expand_stacks(session, [ids[2], ids[5]])
    assert found[:2] == [ids[2], ids[5]]
    assert sorted(found) == sorted(
        [ids[1], ids[2], ids[3], ids[4], ids[5]]
    )  # 4 and 5: Darktable group


async def test_expand_stacks_in_place(session: AsyncSession, ids: dict[int, int]) -> None:
    await create_series(session, [ids[3], ids[1], ids[2]], ordered=True)
    # the series takes the place of its first image given, in series order
    found = await expand_stacks(session, [ids[4], ids[2], ids[1]], in_place=True)
    # 4 and 5: the Darktable group, in its order
    assert found == [ids[4], ids[5], ids[3], ids[1], ids[2]]


async def test_series_edit_api(client: httpx2.AsyncClient, ids: dict[int, int]) -> None:
    series = (
        await client.post("/api/catalog/series", json={"image_ids": [ids[1], ids[2]], "name": "A"})
    ).json()
    added = await client.post(
        f"/api/catalog/series/{series['id']}/add", json={"image_ids": [ids[3]]}
    )
    assert (added.status_code, added.json()["size"]) == (200, 3)
    moved = await client.post(
        f"/api/catalog/series/{series['id']}/move",
        json={"image_ids": [ids[3]], "before_id": ids[1]},
    )
    assert moved.status_code == 200
    members = (await client.get("/api/catalog/images", params={"series": series["id"]})).json()
    assert [i["id"] for i in members["images"]] == [ids[3], ids[1], ids[2]]
    split = await client.post(
        f"/api/catalog/series/{series['id']}/split", json={"first_id": ids[1], "name": "B"}
    )
    assert (split.status_code, split.json()["name"], split.json()["size"]) == (201, "B", 2)
    stacks = await client.post("/api/catalog/series/stacks", json={"image_ids": [ids[2]]})
    assert sorted(stacks.json()["image_ids"]) == sorted([ids[1], ids[2]])
    missing = await client.post("/api/catalog/series/999999/add", json={"image_ids": [ids[1]]})
    assert missing.status_code == 404
    bad = await client.post(
        f"/api/catalog/series/{split.json()['id']}/move", json={"image_ids": [ids[3]]}
    )
    assert bad.status_code == 422


async def test_list_series_sorts_searches_and_pages(
    session: AsyncSession, ids: dict[int, int]
) -> None:
    sprung = (await create_series(session, [ids[1], ids[2], ids[3]], name="Sprung")).id
    page = await list_series(session)
    assert page.total == 2  # the Darktable group and "Sprung"
    assert page.items[-1].id == sprung  # newest capture time first: the group (+60 s) leads
    item = next(s for s in page.items if s.id == sprung)
    assert (item.name, item.size, item.folders, item.cover_id) == ("Sprung", 3, 1, ids[1])
    assert item.first_taken == START and item.last_taken == START + timedelta(seconds=1)
    by_size = await list_series(session, sort="size", descending=False)
    assert [s.size for s in by_size.items] == [2, 3]
    assert [s.name for s in (await list_series(session, query="sPRu")).items] == ["Sprung"]
    assert (await list_series(session, query="100%")).total == 0  # % is no wildcard
    assert (await list_series(session, kind="darktable")).total == 1
    tail = await list_series(session, limit=1, offset=1)
    assert (tail.total, len(tail.items)) == (2, 1)
    with pytest.raises(SeriesError, match="invalid sort"):
        await list_series(session, sort="colour")
    with pytest.raises(SeriesError, match="invalid kind"):
        await list_series(session, kind="nope")


async def test_merge_and_dissolve_many(session: AsyncSession, ids: dict[int, int]) -> None:
    target = (await create_series(session, [ids[1], ids[2]])).id
    other = (await create_series(session, [ids[3], ids[4]])).id
    with pytest.raises(SeriesError, match="at least one"):
        await merge_series(session, target, [target])
    assert (await merge_series(session, target, [other])).size == 4
    assert await dissolve_many(session, [target, target, 999_999]) == 1
    session.expire_all()
    assert (await session.get(CatalogImage, ids[1])).series_id is None  # type: ignore[union-attr]
    assert await dissolve_many(session, []) == 0


async def test_series_overview_api(client: httpx2.AsyncClient, ids: dict[int, int]) -> None:
    a = (
        await client.post("/api/catalog/series", json={"image_ids": [ids[1], ids[2]], "name": "A"})
    ).json()
    b = (
        await client.post("/api/catalog/series", json={"image_ids": [ids[3], ids[4]], "name": "B"})
    ).json()
    listed = (await client.get("/api/catalog/series", params={"sort": "name"})).json()
    assert listed["total"] == 2 and [i["name"] for i in listed["items"]] == ["B", "A"]
    assert (await client.get("/api/catalog/series", params={"sort": "x"})).status_code == 422
    assert (await client.get("/api/catalog/series", params={"limit": 0})).status_code == 422

    merged = await client.post(
        "/api/catalog/series/merge", json={"target_id": a["id"], "series_ids": [b["id"]]}
    )
    assert (merged.json()["name"], merged.json()["size"]) == ("A", 4)
    bad = await client.post(
        "/api/catalog/series/merge", json={"target_id": a["id"], "series_ids": [999_999]}
    )
    assert bad.status_code == 404
    gone = await client.post("/api/catalog/series/dissolve", json={"series_ids": [a["id"]]})
    assert gone.json() == {"count": 1}
    assert (await client.get("/api/catalog/series")).json()["total"] == 0


async def test_series_issues_are_found_and_repaired(
    session: AsyncSession, ids: dict[int, int]
) -> None:
    pair = (await create_series(session, [ids[1], ids[2]], name="Paar")).id
    trio = (await create_series(session, [ids[3], ids[4], ids[5]], name="Trio")).id
    # the Darktable group (images 4, 5) was replaced: only "Paar" and "Trio" are left
    page = await list_series(session, sort="name")
    assert {s.name: s.issues for s in page.items} == {"Paar": ["pair"], "Trio": []}
    assert await series_issue_counts(session) == {"pair": 1, "folders": 0, "cover": 0, "gaps": 0}

    # a gap in the positions, a cover that is not a member
    await session.execute(
        update(CatalogImage).where(CatalogImage.id == ids[5]).values(series_pos=7)
    )
    await session.execute(
        update(CatalogSeries).where(CatalogSeries.id == pair).values(cover_id=ids[3])
    )
    broken = {s.name: s.issues for s in (await list_series(session, sort="name")).items}
    assert broken == {"Paar": ["pair", "cover"], "Trio": ["gaps"]}
    assert [s.name for s in (await list_series(session, issue="gaps")).items] == ["Trio"]
    assert (await list_series(session, issue="any")).total == 2
    with pytest.raises(SeriesError, match="invalid issue"):
        await list_series(session, issue="x")

    assert await repair_series(session, [trio]) == 1  # renumbers only the chosen one ...
    counts = await series_issue_counts(session)
    assert (counts["gaps"], counts["cover"]) == (0, 0)  # ... covers are checked catalog-wide
    fixed = {s.name: s.issues for s in (await list_series(session, sort="name")).items}
    assert fixed == {"Paar": ["pair"], "Trio": []}
    assert await _order(session, trio) == [ids[3], ids[4], ids[5]]
    assert await repair_series(session) == 0


async def test_series_in_several_folders_are_flagged(
    session: AsyncSession, ids: dict[int, int]
) -> None:
    await create_series(session, [ids[1], ids[2], ids[3]])
    await session.execute(
        update(CatalogImage).where(CatalogImage.id == ids[3]).values(folder="/pics/other")
    )
    (flagged,) = (await list_series(session, issue="folders")).items
    assert flagged.folders == 2 and flagged.issues == ["folders"]


async def test_series_issues_api(client: httpx2.AsyncClient, ids: dict[int, int]) -> None:
    await client.post("/api/catalog/series", json={"image_ids": [ids[1], ids[2]], "name": "A"})
    counts = (await client.get("/api/catalog/series/issues")).json()
    assert counts == {"pair": 2, "folders": 0, "cover": 0, "gaps": 0}  # "A" and the Darktable group
    listed = (await client.get("/api/catalog/series", params={"issue": "pair"})).json()
    assert {i["name"]: i["issues"] for i in listed["items"]}["A"] == ["pair"]
    assert (await client.get("/api/catalog/series", params={"issue": "x"})).status_code == 422
    assert (await client.post("/api/catalog/series/repair", json={})).json() == {"count": 0}
