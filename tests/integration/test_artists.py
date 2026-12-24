"""The artist overview: figures, covers and pinning of the artist tags (``specs/artists.md``)."""

import tempfile
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from pathlib import Path

import httpx2
import pytest
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from tests.db import recreate_database, with_database
from yamm.apps.name_tagger import artists as lib
from yamm.apps.name_tagger import names
from yamm.apps.name_tagger.matching import NameKind, Rule, is_artist_path
from yamm.apps.name_tagger.models import CatalogArtist, CatalogName
from yamm.apps.thumbnail_viewer import api as tv_api
from yamm.apps.thumbnail_viewer.catalog import ImageFilter, search_images
from yamm.apps.thumbnail_viewer.filters import describe_filter
from yamm.apps.thumbnail_viewer.models import MEDIA_VIDEO, CatalogImage, CatalogTag
from yamm.apps.thumbnail_viewer.schemas import FilterIn
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.apps.thumbnail_viewer.tagging import (
    assign_tags,
    delete_tag,
    ensure_tags,
    merge_tag,
    rename_tag,
)
from yamm.shared.database import DatabaseSettings, create_engine, create_session_factory

START = datetime(2026, 1, 1)


async def add_image(
    session: AsyncSession,
    path: str,
    *,
    rating: int = 0,
    rejected: bool = False,
    video: bool = False,
    day: int = 0,
) -> int:
    image = CatalogImage(
        path=path, source_path=path, folder=path.rpartition("/")[0],
        filename=path.rpartition("/")[2], version=0, rating=rating, rejected=rejected,
        color_labels=[], imported_at=START + timedelta(days=day),
    )  # fmt: skip
    if video:
        image.media_type = MEDIA_VIDEO
    session.add(image)
    await session.flush()
    return image.id


async def tag_id(session: AsyncSession, path: str) -> int:
    found = await session.scalar(select(CatalogTag.id).where(CatalogTag.path == path))
    assert found is not None, path
    return found


async def by_label(session: AsyncSession) -> dict[str, lib.Artist]:
    return {a.label: a for a in (await lib.overview(session)).artists}


@pytest.fixture
async def catalog(session: AsyncSession) -> dict[str, int]:
    """Two artists, one with a sub-tag, a rejected image and a video; one without images."""
    ids = {
        "a": await add_image(session, "/m/artists/alpha/a.png", rating=2, day=1),
        "b": await add_image(session, "/m/artists/alpha/b.png", rating=4, day=2),
        "c": await add_image(session, "/m/artists/alpha/sketches/c.png", rating=4, day=3),
        "d": await add_image(session, "/m/artists/alpha/d.png", rating=5, rejected=True),
        "e": await add_image(session, "/m/artists/alpha/e.mp4", rating=5, video=True, day=9),
        "f": await add_image(session, "/m/other/f.png", rating=1),
        "g": await add_image(session, "/m/artists/gamma/g.png"),
    }
    await assign_tags(session, [ids["a"], ids["b"], ids["d"], ids["e"]], ["artist|Alpha"])
    # b again through the sub-tag: counted once
    await assign_tags(session, [ids["b"], ids["c"]], ["artist|Alpha|sketches"])
    await assign_tags(session, [ids["f"]], ["landscape"])
    await assign_tags(session, [ids["g"]], ["artist|gamma"])
    await assign_tags(session, [ids["g"]], ["artist|gamma|old|deep"])
    tag = (await assign_tags(session, [ids["f"]], ["artist|beta"]))[0]
    await session.execute(
        text("DELETE FROM catalog_image_tags WHERE tag_id = :t"), {"t": tag.id}
    )  # beta keeps its tag, but has no images
    return ids


async def test_figures_and_cover_by_default(session: AsyncSession, catalog) -> None:
    found = await lib.overview(session)
    assert [a.label for a in found.artists] == ["Alpha", "beta", "gamma"]
    alpha = (await by_label(session))["Alpha"]
    # a, b, c and the video; b twice (tag and sub-tag) counts once; d is rejected
    assert (alpha.images, alpha.videos, alpha.rated, alpha.rejected) == (4, 1, 4, 1)
    assert alpha.avg_rating == pytest.approx((2 + 4 + 4 + 5) / 4)
    assert alpha.last_imported == START + timedelta(days=9)
    # best rated image (the video and the rejected one are rated better): newest of b, c
    assert (alpha.cover_id, alpha.cover_chosen) == (catalog["c"], False)
    beta = (await by_label(session))["beta"]
    assert (beta.images, beta.cover_id, beta.avg_rating) == (0, None, None)
    # sub-tags two levels down are no artists of their own
    assert "old" not in await by_label(session)


async def test_a_chosen_cover_is_never_a_rejected_one(session: AsyncSession, catalog) -> None:
    alpha = await tag_id(session, "artist|Alpha")
    artist = await lib.change(session, alpha, cover_id=catalog["a"])
    assert (artist.cover_id, artist.cover_chosen) == (catalog["a"], True)
    await session.execute(
        update(CatalogImage).where(CatalogImage.id == catalog["a"]).values(rejected=True)
    )
    artist = (await by_label(session))["Alpha"]
    assert (artist.cover_id, artist.cover_chosen) == (catalog["c"], False)
    # taken back: the choice counts again
    await session.execute(
        update(CatalogImage).where(CatalogImage.id == catalog["a"]).values(rejected=False)
    )
    assert (await by_label(session))["Alpha"].cover_id == catalog["a"]
    with pytest.raises(lib.ArtistError, match="rejected"):
        await lib.change(session, alpha, cover_id=catalog["d"])
    with pytest.raises(lib.ArtistError):
        await lib.change(session, alpha, cover_id=catalog["f"])  # not the artist's
    artist = await lib.change(session, alpha, reset_cover=True)
    assert (artist.cover_id, artist.cover_chosen) == (catalog["c"], False)
    assert await session.get(CatalogArtist, alpha) is None


async def test_only_artists_can_be_changed(session: AsyncSession, catalog) -> None:
    for path in ("landscape", "artist", "artist|Alpha|sketches"):
        with pytest.raises(lib.UnknownArtist):
            await lib.change(session, await tag_id(session, path), pinned=True)
    with pytest.raises(lib.UnknownArtist):
        await lib.covers(session, await tag_id(session, "landscape"))


async def test_pinning(session: AsyncSession, catalog) -> None:
    gamma = await tag_id(session, "artist|gamma")
    pinned = (await lib.change(session, gamma, pinned=True)).pinned_at
    assert pinned is not None
    # pinning again keeps the time
    assert (await lib.change(session, gamma, pinned=True)).pinned_at == pinned
    assert (await lib.change(session, gamma, pinned=False)).pinned_at is None
    assert await session.get(CatalogArtist, gamma) is None


async def test_covers_to_choose_from(session: AsyncSession, catalog) -> None:
    alpha = await tag_id(session, "artist|Alpha")
    # rejected left out, the video last, best rated and newest first
    assert await lib.covers(session, alpha) == [
        catalog["c"], catalog["b"], catalog["a"], catalog["e"],
    ]  # fmt: skip
    assert await lib.covers(session, alpha, limit=1) == [catalog["c"]]


async def test_cover_and_pin_follow_the_tag(session: AsyncSession, catalog) -> None:
    alpha = await tag_id(session, "artist|Alpha")
    gamma = await tag_id(session, "artist|gamma")
    await lib.change(session, alpha, cover_id=catalog["b"], pinned=True)
    await rename_tag(session, alpha, "Alpha Studio")
    artist = (await by_label(session))["Alpha Studio"]
    assert (artist.cover_id, artist.pinned_at is not None) == (catalog["b"], True)
    # merged into a tag without a row: it takes the source's
    target = (await merge_tag(session, alpha, gamma)).id
    session.expire_all()
    row = await session.get(CatalogArtist, target)
    assert row is not None and row.cover_id == catalog["b"]
    assert (await by_label(session))["gamma"].cover_id == catalog["b"]
    await delete_tag(session, target)
    session.expire_all()
    assert await session.get(CatalogArtist, target) is None


async def test_merging_keeps_the_targets_row(session: AsyncSession, catalog) -> None:
    alpha = await tag_id(session, "artist|Alpha")
    gamma = await tag_id(session, "artist|gamma")
    await lib.change(session, alpha, cover_id=catalog["b"])
    await lib.change(session, gamma, cover_id=catalog["g"])
    await merge_tag(session, alpha, gamma)
    session.expire_all()
    assert (await by_label(session))["gamma"].cover_id == catalog["g"]


async def test_spellings_folder_and_proposed(session: AsyncSession, catalog) -> None:
    await names.set_rules(session, [Rule("/m/artists", (NameKind.ARTIST,))])
    alpha = await tag_id(session, "artist|Alpha")
    session.add_all([
        CatalogName(kind="artist", label="alpha", spellings=["alphasfm", "Alpha Art"],
                    state="approved", tag_id=alpha),
        CatalogName(kind="artist", label="waiting", state="proposed"),
        CatalogName(kind="series", label="other", state="proposed"),
    ])  # fmt: skip
    await session.flush()
    found = await lib.overview(session)
    artist = next(a for a in found.artists if a.label == "Alpha")
    assert artist.spellings == ["alphasfm", "Alpha Art"]  # the label itself left out
    assert artist.named
    assert not next(a for a in found.artists if a.label == "gamma").named
    # the artist level of the rule, not the sub-folder ``sketches``
    assert artist.folder == "/m/artists/alpha"
    assert next(a for a in found.artists if a.label == "gamma").folder == "/m/artists/gamma"
    assert found.proposed == 1


async def test_no_artist_tag(session: AsyncSession) -> None:
    assert (await lib.overview(session)).artists == []


@pytest.fixture
async def factory(
    test_database: DatabaseSettings,
) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """A catalog of its own: the API commits."""
    database = await recreate_database(with_database(test_database.url, "yamm_artists_test"))
    engine = create_engine(database)
    sessions = create_session_factory(engine)
    yield sessions
    await engine.dispose()


@asynccontextmanager
async def _client(factory, kind: str) -> AsyncGenerator[httpx2.AsyncClient]:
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
                transport=httpx2.ASGITransport(app=app), base_url="http://t"
            ) as client,
        ):
            yield client


async def test_the_api_needs_name_tags(factory) -> None:
    async with _client(factory, "photo") as client:
        assert (await client.get("/api/artists")).status_code == 403
        assert (await client.patch("/api/artists/1", json={"pinned": True})).status_code == 403


async def test_the_api(factory) -> None:
    async with factory() as session:
        good = await add_image(session, "/m/artists/x/one.png", rating=3)
        bad = await add_image(session, "/m/artists/x/two.png", rejected=True)
        await assign_tags(session, [good, bad], ["artist|x"])
        await assign_tags(session, [good], ["landscape"])
        artist = await tag_id(session, "artist|x")
        other = await tag_id(session, "landscape")
        await session.commit()
    async with _client(factory, "digital_art") as client:
        listed = await client.get("/api/artists")
        assert listed.status_code == 200, listed.text
        body = listed.json()
        assert body["proposed"] == 0
        assert [(a["label"], a["images"], a["cover_id"]) for a in body["artists"]] == [
            ("x", 1, good)
        ]
        pinned = await client.patch(f"/api/artists/{artist}", json={"pinned": True})
        assert pinned.status_code == 200 and pinned.json()["pinned_at"] is not None
        # cover left out: unchanged; ``null``: back to the one by default
        chosen = await client.patch(f"/api/artists/{artist}", json={"cover_id": good})
        assert chosen.json()["cover_chosen"] is True
        assert chosen.json()["pinned_at"] is not None
        reset = await client.patch(f"/api/artists/{artist}", json={"cover_id": None})
        assert reset.json()["cover_chosen"] is False
        refused = await client.patch(f"/api/artists/{artist}", json={"cover_id": bad})
        assert refused.status_code == 422
        unknown = await client.patch(f"/api/artists/{other}", json={"pinned": True})
        assert unknown.status_code == 404
        assert (await client.get(f"/api/artists/{artist}/covers")).json() == [good]
        assert (await client.get(f"/api/artists/{other}/covers")).status_code == 404


# --- the artist field of the catalog filter (specs/artist-filter.md) ---


async def found(session: AsyncSession, **criteria: object) -> set[str]:
    """File names of the images matching an :class:`ImageFilter` with ``criteria``."""
    result = await search_images(session, ImageFilter(include_rejected=True, **criteria))  # pyright: ignore[reportArgumentType]
    return {image.filename for image in result.images}


async def test_artists_are_any_of_them_and_with_the_rest(session: AsyncSession, catalog) -> None:
    alpha_and_gamma = {"a.png", "b.png", "c.png", "d.png", "e.mp4", "g.png"}
    assert await found(session, artists=("artist|Alpha", "artist|gamma")) == alpha_and_gamma
    # sub-tags count for their artist even without ``include_children``
    assert await found(session, artists=("artist|alpha",), include_children=False) == {
        "a.png", "b.png", "c.png", "d.png", "e.mp4",
    }  # fmt: skip
    # ANDed with the tags, whatever their own match
    both = await found(
        session, artists=("artist|Alpha", "artist|gamma"), tags=("artist|Alpha|sketches",),
        match_all=False,
    )  # fmt: skip
    assert both == {"b.png", "c.png"}
    # excluded tags still leave images out
    assert await found(
        session, artists=("artist|Alpha",), exclude_tags=("artist|Alpha|sketches",)
    ) == {"a.png", "d.png", "e.mp4"}


async def test_unknown_artists_are_skipped(session: AsyncSession, catalog) -> None:
    assert await found(session, artists=("artist|Alpha", "artist|gone")) == {
        "a.png", "b.png", "c.png", "d.png", "e.mp4",
    }  # fmt: skip
    assert await found(session, artists=("artist|gone",)) == set()


def test_artist_paths() -> None:
    assert is_artist_path("artist|Ann") and is_artist_path("Artist|the Bob")
    assert not is_artist_path("artist") and not is_artist_path("artist|")
    assert not is_artist_path("artist|Ann|sketches") and not is_artist_path("landscape|Ann")


async def test_the_api_filters_by_artist(factory) -> None:
    async with factory() as session:
        one = await add_image(session, "/m/artists/x/one.png", rating=3)
        two = await add_image(session, "/m/artists/y/two.png", rating=3)
        three = await add_image(session, "/m/other/three.png", rating=3)
        await assign_tags(session, [one], ["artist|x"])
        await assign_tags(session, [two], ["artist|y"])
        await assign_tags(session, [one, three], ["beach"])
        await session.commit()
    async with _client(factory, "digital_art") as client:
        got = await client.get("/api/catalog/images", params={"artist": ["artist|x", "artist|y"]})
        assert got.status_code == 200, got.text
        assert {i["id"] for i in got.json()["images"]} == {one, two}
        body = {"filter": {"artists": ["artist|x", "artist|y"], "tags": ["beach"]}}
        posted = await client.post("/api/catalog/images", json=body)
        assert posted.status_code == 200, posted.text
        assert [i["id"] for i in posted.json()["images"]] == [one]
        assert (
            await client.get("/api/catalog/images", params={"artist": "beach"})
        ).status_code == 422
        wrong = await client.post(
            "/api/catalog/images", json={"filter": {"artists": ["artist|x|y"]}}
        )
        assert wrong.status_code == 422
    assert describe_filter(FilterIn(artists=["artist|x", "artist|y"])).endswith("Artist: x | y")


# --- works and characters (specs/serien-figuren.md) ---


async def name(session: AsyncSession, kind: str, path: str, state: str = "approved") -> int:
    """An approved name of ``kind`` on the tag ``path`` (created if missing)."""
    found = await session.scalar(select(CatalogTag.id).where(CatalogTag.path == path))
    if found is None:
        found = (await ensure_tags(session, [path]))[0].id
    session.add(CatalogName(kind=kind, label=path.rpartition("|")[2], state=state, tag_id=found))
    await session.flush()
    return found


@pytest.fixture
async def works(session: AsyncSession) -> dict[str, int]:
    """Final Fantasy with Tifa and Aerith; Witcher without characters; a loose character."""
    ids = {
        "t1": await add_image(session, "/m/anime/ff/tifa/1.png", rating=4),
        "t2": await add_image(session, "/m/anime/ff/tifa/2.png", rating=2),
        "a1": await add_image(session, "/m/anime/ff/aerith/1.png", rating=5),
        "f1": await add_image(session, "/m/anime/ff/3.png"),
        "w1": await add_image(session, "/m/anime/witcher/1.png", rejected=True),
        "x1": await add_image(session, "/m/other/x.png"),
    }
    await assign_tags(session, [ids["t1"], ids["t2"]], ["Final Fantasy|Tifa"])
    await assign_tags(session, [ids["a1"]], ["Final Fantasy|Aerith"])
    await assign_tags(session, [ids["f1"]], ["Final Fantasy"])
    await assign_tags(session, [ids["w1"]], ["Witcher"])
    await assign_tags(session, [ids["x1"]], ["misc|Loose"])
    for path in ("Final Fantasy", "Witcher"):
        await name(session, "series", path)
    for path in ("Final Fantasy|Tifa", "Final Fantasy|Aerith", "misc|Loose"):
        await name(session, "character", path)
    await name(session, "character", "Final Fantasy|Yuffie", state="proposed")
    return ids


async def test_works_and_their_characters(session: AsyncSession, works) -> None:
    await names.set_rules(session, [Rule("/m/anime", (NameKind.SERIES, NameKind.CHARACTER))])
    found, loose = await lib.works(session)
    by = {w.label: w for w in found.artists}
    assert list(by) == ["Final Fantasy", "Witcher"]
    ff = by["Final Fantasy"]
    # the work counts the images of its characters
    assert (ff.kind, ff.images, ff.characters, ff.folder) == ("series", 4, 2, "/m/anime/ff")
    assert (by["Witcher"].images, by["Witcher"].rejected, by["Witcher"].cover_id) == (0, 1, None)
    assert found.proposed == 0
    assert [c.label for c in loose] == ["Loose"]

    head, characters = await lib.characters_of(session, ff.tag_id)
    assert head.tag_id == ff.tag_id
    assert [(c.label, c.images, c.work) for c in characters] == [
        ("Aerith", 1, "Final Fantasy"), ("Tifa", 2, "Final Fantasy"),
    ]  # fmt: skip
    tifa = characters[1]
    assert (tifa.cover_id, tifa.folder) == (works["t1"], "/m/anime/ff/tifa")
    all_characters = await lib.overview(session, kind=lib.CardKind.CHARACTER)
    assert all_characters.proposed == 1

    # covers and pinning hold for works and characters too
    changed = await lib.change(session, tifa.tag_id, cover_id=works["t2"], pinned=True)
    assert (changed.kind, changed.cover_id, changed.pinned_at is not None) == (
        "character", works["t2"], True,
    )  # fmt: skip
    assert (await lib.change(session, ff.tag_id, pinned=True)).kind == "series"
    with pytest.raises(lib.UnknownArtist):
        await lib.characters_of(session, tifa.tag_id)
    with pytest.raises(lib.UnknownArtist):  # a tag without a name is no card
        await lib.change(session, await tag_id(session, "misc"), pinned=True)


async def test_works_filter(session: AsyncSession, works, catalog) -> None:
    ff = {"1.png", "2.png", "3.png"}  # tifa 1, 2, aerith 1 (same name), ff 3
    assert await found(session, works=("Final Fantasy",)) == ff
    assert await found(session, works=("Final Fantasy|Tifa", "Witcher")) == {"1.png", "2.png"}
    await assign_tags(session, [works["t1"]], ["artist|Alpha"])
    # artists and works are ANDed
    assert await found(session, artists=("artist|Alpha",), works=("final fantasy|tifa",)) == {
        "1.png"
    }
    assert await found(session, works=("gone",)) == set()


async def test_the_works_api(factory) -> None:
    async with factory() as session:
        one = await add_image(session, "/m/anime/ff/tifa/1.png", rating=3)
        await assign_tags(session, [one], ["Final Fantasy|Tifa"])
        ff = await name(session, "series", "Final Fantasy")
        await name(session, "character", "Final Fantasy|Tifa")
        await session.commit()
    async with _client(factory, "digital_art") as client:
        listed = (await client.get("/api/artists/works")).json()
        assert [(w["label"], w["characters"], w["kind"]) for w in listed["artists"]] == [
            ("Final Fantasy", 1, "series")
        ]
        work = (await client.get(f"/api/artists/works/{ff}")).json()
        assert [c["label"] for c in work["characters"]] == ["Tifa"]
        assert work["characters"][0]["work"] == "Final Fantasy"
        everyone = (await client.get("/api/artists/characters")).json()
        assert [c["label"] for c in everyone["artists"]] == ["Tifa"]
        url = "/api/catalog/images"
        got = await client.get(url, params={"work": "Final Fantasy|Tifa"})
        assert [i["id"] for i in got.json()["images"]] == [one]
        assert (await client.get(url, params={"work": "artist|x"})).status_code == 422
        wrong = await client.post(url, json={"filter": {"works": ["artist|x"]}})
        assert wrong.status_code == 422
