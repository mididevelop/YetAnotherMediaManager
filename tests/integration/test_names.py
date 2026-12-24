"""The list of names of a catalog and the tags they give (``specs/namen.md``)."""

import tempfile
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import httpx2
import pytest
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from tests.db import recreate_database, with_database
from yamm.apps.name_tagger import names as lib
from yamm.apps.name_tagger.matching import NameKind, Rule
from yamm.apps.name_tagger.models import CatalogName, CatalogNameRule, CatalogNameTag
from yamm.apps.thumbnail_viewer import api as tv_api
from yamm.apps.thumbnail_viewer.catalog import tags_of_images
from yamm.apps.thumbnail_viewer.folder_deletion import delete_folder
from yamm.apps.thumbnail_viewer.models import CatalogImage, CatalogImageTag, CatalogTag
from yamm.apps.thumbnail_viewer.relocate import relocate
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.apps.thumbnail_viewer.tagging import assign_tags, merge_tag, rename_tag, unassign_tags
from yamm.shared.database import DatabaseSettings, create_engine, create_session_factory

FILES = [
    "artists/rrostek/one.png",
    "artists/ganseki/two.png",
    "anime/A-E/borderlands/maya/three.png",
    "anime/T-Z/the last of us/ellie/four.png",
    "anime/T-Z/the last of us/misc/last_of_us rrosteksfm.png",
    "new/autodesk_maya.webm",
    "new/borderlands_2 maya rrosteksfm.webm",
    "new/car_wash.png",
]
RULES = [
    Rule("/m/artists", (NameKind.ARTIST,)),
    Rule("/m/anime", (None, NameKind.SERIES, NameKind.CHARACTER)),
]


@pytest.fixture
async def factory(test_database: DatabaseSettings, monkeypatch: pytest.MonkeyPatch):
    """A catalog of its own: the job commits."""
    monkeypatch.setattr("yamm.apps.name_tagger.matching.MIN_CHARACTER_IMAGES", 1)
    database = await recreate_database(with_database(test_database.url, "yamm_names_test"))
    engine = create_engine(database)
    sessions = create_session_factory(engine)
    async with sessions() as session:
        for name in FILES:
            await add_image(session, f"/m/{name}")
        await assign_tags(session, [(await ids(session))["four"]], ["last of us|ellie"])
        await assign_tags(session, [(await ids(session))["two"]], ["ganseki"])
        await assign_tags(session, [(await ids(session))["car_wash"]], ["car"])
        await lib.set_rules(session, RULES)
        await session.commit()
    yield sessions
    await engine.dispose()


async def add_image(session: AsyncSession, path: str) -> None:
    image = CatalogImage(
        path=path, source_path=path, folder=path.rpartition("/")[0],
        filename=path.rpartition("/")[2], version=0, rating=0, rejected=False, color_labels=[],
    )  # fmt: skip
    session.add(image)
    await session.flush()


async def ids(session: AsyncSession) -> dict[str, int]:
    rows = await session.execute(select(CatalogImage.filename, CatalogImage.id))
    return {Path(name).stem: image_id for name, image_id in rows}


async def names(session: AsyncSession) -> dict[str, CatalogName]:
    return {f"{n.kind}:{n.label}": n for n in (await lib.all_names(session)).values()}


async def tags(session: AsyncSession) -> dict[str, list[str]]:
    by_id = await tags_of_images(session, list((await ids(session)).values()))
    return {stem: by_id[i].all for stem, i in (await ids(session)).items() if i in by_id}


async def approve_all(factory) -> None:
    await lib.refresh(factory)
    async with factory() as session:
        await lib.approve(session, [n.id for n in await session.scalars(select(CatalogName))])
        await session.commit()
    await lib.refresh(factory)


async def test_names_are_proposed_from_folders_and_tags(factory) -> None:
    progress = await lib.refresh(factory)
    async with factory() as session:
        found = await names(session)
        assert set(found) == {
            "artist:ganseki", "artist:rrostek",
            "series:borderlands", "series:the last of us",
            "character:maya", "character:ellie", "other:car",
        }  # fmt: skip
        assert progress.proposed == 7
        assert progress.assigned == 0  # nothing is approved yet
        assert found["artist:rrostek"].spellings == ["rrosteksfm"]
        assert (found["artist:rrostek"].images, found["artist:rrostek"].elsewhere) == (3, 2)
        maya = found["character:maya"]
        assert (maya.images, maya.elsewhere, maya.unsure) == (2, 1, 1)
        paths = await lib.tag_paths(session)
        rows = await lib.all_names(session)
        assert lib.path_of(found["series:the last of us"], rows, paths) == "last of us"
        assert lib.path_of(found["character:ellie"], rows, paths) == "last of us|ellie"
        assert lib.path_of(maya, rows, paths) == "borderlands|maya"
    again = await lib.refresh(factory)
    assert (again.proposed, again.assigned) == (0, 0)


async def test_approved_names_give_tags(factory) -> None:
    await approve_all(factory)
    async with factory() as session:
        assert await tags(session) == {
            "one": ["artist|rrostek"],
            "two": ["artist|ganseki"],
            "three": ["borderlands|maya"],  # the series is implied
            "four": ["last of us|ellie"],
            "last_of_us rrosteksfm": ["artist|rrostek", "last of us"],
            "borderlands_2 maya rrosteksfm": ["artist|rrostek", "borderlands|maya"],
            "car_wash": ["car"],
        }
        # the tag of that name became the artist's; the spellings are synonyms
        assert "ganseki" not in (await lib.tag_paths(session)).values()
        synonyms = await session.scalar(
            select(CatalogTag.synonyms).where(CatalogTag.path == "artist|rrostek")
        )
        assert synonyms == ["rrosteksfm"]
        image = (await tags_of_images(session, [(await ids(session))["one"]])).popitem()[1]
        assert image.names == image.user == ["artist|rrostek"]
        car = (await tags_of_images(session, [(await ids(session))["car_wash"]])).popitem()[1]
        assert (car.names, car.user) == ([], ["car"])


async def test_new_images_get_their_tags_and_new_names_wait(factory) -> None:
    await approve_all(factory)
    async with factory() as session:
        await add_image(session, "/m/artists/rrostek/five.png")
        await add_image(session, "/m/artists/newcomer/six.png")
        await session.commit()
    progress = await lib.refresh(factory)
    assert (progress.proposed, progress.assigned, progress.tagged) == (1, 1, 1)
    async with factory() as session:
        assert (await tags(session))["five"] == ["artist|rrostek"]
        assert "six" not in await tags(session)
        assert (await names(session))["artist:newcomer"].state == lib.PROPOSED


async def test_a_removed_tag_does_not_return(factory) -> None:
    await approve_all(factory)
    async with factory() as session:
        one = (await ids(session))["one"]
        tag = (await names(session))["artist:rrostek"].tag_id
        assert tag is not None
        await unassign_tags(session, [one], [tag])
        await session.commit()
    assert (await lib.refresh(factory)).assigned == 0
    # not even after taking the name back and approving it again
    async with factory() as session:
        name = (await names(session))["artist:rrostek"]
        assert await lib.set_aside(session, [name.id], lib.PROPOSED) == 2
        assert not any("artist|rrostek" in t for t in (await tags(session)).values())
        await lib.approve(session, [name.id])
        await session.commit()
    assert (await lib.refresh(factory)).assigned == 2
    async with factory() as session:
        assert "one" not in await tags(session)


async def test_taking_back_keeps_tags_given_by_hand(factory) -> None:
    await approve_all(factory)
    async with factory() as session:
        await assign_tags(session, [(await ids(session))["one"]], ["artist|rrostek"])
        name = (await names(session))["artist:rrostek"]
        await lib.set_aside(session, [name.id], lib.IGNORED)
        assert [s for s, t in (await tags(session)).items() if "artist|rrostek" in t] == ["one"]
        await session.commit()
    # ignored: neither proposed again nor given
    assert (await lib.refresh(factory)).proposed == 0


async def test_a_series_gives_way_to_its_character(factory) -> None:
    await lib.refresh(factory)
    async with factory() as session:
        await lib.approve(session, [(await names(session))["series:borderlands"].id])
        await session.commit()
    await lib.refresh(factory)
    async with factory() as session:
        assert (await tags(session))["three"] == ["borderlands"]
        # approving a character approves its series
        await lib.approve(session, [(await names(session))["character:maya"].id])
        await session.commit()
    await lib.refresh(factory)
    async with factory() as session:
        assert (await tags(session))["three"] == ["borderlands|maya"]
        noted = select(func.count()).select_from(CatalogNameTag)
        assert await session.scalar(noted) == 2  # three, and borderlands_2 maya


async def test_forgotten_names_are_proposed_again_if_still_found(factory) -> None:
    await lib.refresh(factory)
    async with factory() as session:
        found = await names(session)
        await lib.approve(session, [found["artist:rrostek"].id])
        ignored = [found[k].id for k in ("series:borderlands", "artist:ganseki", "other:car")]
        await lib.set_aside(session, ignored, lib.IGNORED)
        await lib.add(session, NameKind.OTHER, "set title", None, lib.IGNORED)
        await session.commit()
    async with factory() as session:
        found = await names(session)
        gone = [found[k].id for k in ("artist:rrostek", "artist:ganseki", "other:set title")]
        # an approved name stays, and so does the series of a name that stays
        assert await lib.forget(session, [*gone, found["series:borderlands"].id]) == 2
        await session.commit()
        left = await names(session)
        assert left["artist:rrostek"].state == lib.APPROVED
        assert left["series:borderlands"].state == lib.PROPOSED
        assert left["other:car"].state == lib.IGNORED
        assert not {"artist:ganseki", "other:set title"} & set(left)
    await lib.refresh(factory)
    async with factory() as session:
        found = await names(session)
        assert found["artist:ganseki"].state == lib.PROPOSED
        assert "other:set title" not in found


async def test_changing_a_name(factory) -> None:
    await approve_all(factory)
    async with factory() as session:
        found = await names(session)
        maya = found["character:maya"]
        await lib.change(session, maya.id, lib.NameChange(label="Maya the Siren"))
        assert maya.spellings == ["maya"]
        await lib.change(session, maya.id, lib.NameChange(anywhere=True))
        await session.commit()
    await lib.refresh(factory)
    async with factory() as session:
        all_tags = await tags(session)
        assert all_tags["three"] == ["borderlands|Maya the Siren"]
        assert all_tags["autodesk_maya"] == ["borderlands|Maya the Siren"]
        maya = (await names(session))["character:Maya the Siren"]
        # "autodesk maya", ignored, keeps the shorter name away
        await lib.add(session, NameKind.OTHER, "autodesk maya", None, lib.IGNORED)
        await lib.change(session, maya.id, lib.NameChange(spellings=("maya",), tag_path="x|maya"))
        await session.commit()
    await lib.refresh(factory)
    async with factory() as session:
        all_tags = await tags(session)
        assert all_tags["three"] == ["borderlands", "x|maya"]  # no longer implies it
        assert "autodesk_maya" not in all_tags
        with pytest.raises(lib.NamesError, match="belongs to"):
            await lib.add(session, NameKind.ARTIST, "RROSTEKsfm", None, lib.PROPOSED)
        with pytest.raises(lib.NamesError, match="series"):
            await lib.add(session, NameKind.CHARACTER, "nobody", None, lib.PROPOSED)
        with pytest.raises(lib.NameNotFoundError):
            await lib.approve(session, [999_999])


async def test_names_follow_their_tag(factory) -> None:
    await approve_all(factory)
    async with factory() as session:
        found = await names(session)
        rrostek, ganseki = found["artist:rrostek"], found["artist:ganseki"]
        assert rrostek.tag_id is not None and ganseki.tag_id is not None
        await rename_tag(session, rrostek.tag_id, "R. Rostek")
        # a change keeps the renamed tag
        await lib.change(session, rrostek.id, lib.NameChange(anywhere=False))
        assert rrostek.tag_id is not None
        assert (await lib.tag_paths(session))[rrostek.tag_id] == "artist|R. Rostek"
        # merging tags moves the name, deleting one proposes it again
        kept = rrostek.tag_id
        await merge_tag(session, ganseki.tag_id, kept)
        await session.refresh(ganseki)
        assert ganseki.tag_id == kept
        await session.execute(delete(CatalogTag).where(CatalogTag.path == "car"))
        await session.commit()
    await lib.refresh(factory)
    async with factory() as session:
        assert (await names(session))["other:car"].state == lib.PROPOSED
        assert (await tags(session))["two"] == ["artist|R. Rostek"]


async def test_merging_names(factory) -> None:
    async with factory() as session:
        await add_image(session, "/m/anime/A-E/boderlands/maya/seven.png")
        await add_image(session, "/m/anime/A-E/boderlands/lilith/eight.png")
        await session.commit()
    await lib.refresh(factory)
    async with factory() as session:
        found = await names(session)
        wrong = next(n for k, n in found.items() if k == "series:boderlands")
        await lib.merge(session, wrong.id, found["series:borderlands"].id)
        await session.commit()
    again = await lib.refresh(factory)
    assert again.proposed == 0
    async with factory() as session:
        found = await names(session)
        assert "series:boderlands" not in found
        series = found["series:borderlands"]
        assert series.spellings == ["boderlands"]
        characters = [found["character:maya"], found["character:lilith"]]
        assert {c.series_id for c in characters} == {series.id}
        with pytest.raises(lib.NamesError, match="same kind"):
            await lib.merge(session, series.id, found["artist:rrostek"].id)


async def test_rules_follow_their_folder(factory, tmp_path: Path) -> None:
    async with factory() as session:
        await relocate(session, "/m/artists", "/m/people", force=True)
        rules = list(await session.scalars(select(CatalogNameRule.dir)))
        assert sorted(rules) == ["/m/anime", "/m/people"]
        folder = tmp_path / "gone"
        folder.mkdir()
        session.add(CatalogNameRule(dir=str(folder), levels=["artist"]))
        await session.commit()
    await delete_folder(factory, folder, tmp_path / "trash")
    async with factory() as session:
        assert str(folder) not in set(await session.scalars(select(CatalogNameRule.dir)))


@asynccontextmanager
async def _client(factory, kind: str) -> AsyncIterator[tuple[httpx2.AsyncClient, object]]:
    async with factory() as session:
        await session.execute(text("UPDATE catalog_info SET kind = :k"), {"k": kind})
        await session.commit()
        url = session.bind.url.render_as_string(hide_password=False)
    # own cache and trash: the defaults are the project's real folders
    with tempfile.TemporaryDirectory(prefix="yamm-test-") as raw:
        scratch = Path(raw)
        settings = ThumbnailViewerSettings(
            database=DatabaseSettings(url), cache_dir=scratch / "cache", trash_dir=scratch / "trash"
        )
        app = tv_api.create_app(settings)
        async with (
            app.router.lifespan_context(app),
            httpx2.AsyncClient(
                transport=httpx2.ASGITransport(app=app), base_url="http://test"
            ) as client,
        ):
            yield client, app.state.yamm


async def test_the_api(factory) -> None:
    async with factory() as session:
        await session.execute(delete(CatalogNameRule))
        await session.commit()
    async with _client(factory, "digital_art") as (client, state):
        listed = (await client.get("/api/names")).json()
        assert (listed["rules"], listed["names"]) == ([], [])
        (suggested,) = listed["suggested_rules"]
        assert (suggested["dir"], suggested["levels"]) == (
            "/m/artists",
            ["artist", "known", "known"],
        )
        assert suggested["examples"] == ["ganseki", "rrostek"]
        bad = await client.put("/api/names/rules", json={"rules": [{"dir": "x", "levels": []}]})
        assert bad.status_code == 422
        rules = [{"dir": r.dir, "levels": [k or "" for k in r.levels]} for r in RULES]
        assert (await client.put("/api/names/rules", json={"rules": rules})).status_code == 200
        job = await client.post("/api/names/scan")
        assert job.status_code == 202 and job.json()["kind"] == "names"
        await state.jobs.wait_idle()
        found = {n["label"]: n for n in (await client.get("/api/names")).json()["names"]}
        assert found["ganseki"]["takes_over"] == "ganseki"
        assert found["the last of us"]["tag"] == "last of us"
        assert found["the last of us"]["tag_exists"] and not found["maya"]["tag_exists"]
        shown = (await client.get(f"/api/names/{found['maya']['id']}/examples")).json()
        assert [e["how"] for e in shown] == ["unsure", "named", "folder"]
        approved = await client.post("/api/names/approve", json={"ids": [found["rrostek"]["id"]]})
        assert approved.status_code == 200
        await client.post("/api/names/scan")
        await state.jobs.wait_idle()
        page = (await client.get("/api/catalog/images", params={"tags": "artist|rrostek"})).json()
        assert page["total"] == 3
        assert page["images"][0]["name_tags"] == ["artist|rrostek"]
        path = f"/api/names/{found['rrostek']['id']}"
        assert (await client.patch(path, json={"anywhere": False})).status_code == 200
        assert (await client.patch("/api/names/99999", json={})).status_code == 404
        reset = await client.post("/api/names/reset", json={"ids": [found["rrostek"]["id"]]})
        assert reset.json() == {"removed": 0}  # taken back by the change, not given anew yet
        forgotten = await client.post("/api/names/forget", json={"ids": [found["car"]["id"]]})
        assert forgotten.json() == {"forgotten": 1}


async def test_only_types_with_names(factory) -> None:
    async with _client(factory, "generative") as (client, _):
        assert (await client.get("/api/names")).status_code == 403


async def test_the_check_after_an_import_gives_tags(factory) -> None:
    await approve_all(factory)
    async with factory() as session:
        await add_image(session, "/m/artists/rrostek/five.png")
        await session.commit()
    async with _client(factory, "mixed") as (client, state):
        await client.post("/api/catalog/maintenance", json={"thumbnails": False})
        await state.jobs.wait_idle()
    async with factory() as session:
        assert (await tags(session))["five"] == ["artist|rrostek"]
        await session.execute(update(CatalogImageTag).values(source="user"))
