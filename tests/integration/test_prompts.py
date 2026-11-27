"""Prompts: sidecars next to the images are read, linked, searched, marked and exported."""

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path

import httpx2
import pytest
from PIL import Image
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.prompt_manager.queries import search_terms
from yamm.apps.thumbnail_viewer import api as tv_api
from yamm.apps.thumbnail_viewer.models import CatalogImage
from yamm.apps.thumbnail_viewer.settings import ThumbnailViewerSettings
from yamm.apps.thumbnail_viewer.xmp import XmpMetadata, read_sidecar, render_sidecar
from yamm.apps.upscaler import UpscalerSettings
from yamm.shared.catalog_profile import CatalogKind
from yamm.shared.database import DatabaseSettings

from .catalog_data import clear_catalog

FOX = "a red fox in the snow"
MOUNTAIN = "a man climbing a steep mountain"


def _factory(session: AsyncSession):  # noqa: ANN202
    @asynccontextmanager
    async def factory() -> AsyncIterator[AsyncSession]:
        yield session

    return factory


def _write_folder(folder: Path) -> None:
    folder.mkdir(parents=True)
    for name in ("a.jpg", "b.png", "c.jpg", "d.jpg"):
        Image.new("RGB", (20, 10), "blue").save(folder / name)
    meta = {"date": 1766015762937, "rating": 0, "w": 768, "h": 768}
    # legacy layout, linked by meta.id although the file is named differently
    (folder / "x.info.json").write_text(
        json.dumps({"meta": meta | {"id": "a"}, "info": {"prompt": FOX, "seed": "11"}})
    )
    # tornado layout, linked by "filename"
    (folder / "b.json").write_text(
        json.dumps({"filename": "b.png", "prompt": MOUNTAIN, "seed": "22", "cfgScale": 7})
    )
    # canonical layout with an unknown id: linked by its own file name, same text as a
    (folder / "c.info.json").write_text(
        json.dumps(
            {
                "meta": meta | {"id": "gone"},
                "prompt": {"core": f"  {FOX} "},
                "gen": {"seed": 33, "model": "sdxl"},
            }
        )
    )
    (folder / "notes.json").write_text(json.dumps({"format": "something else"}))
    (folder / "broken.json").write_text("{not json")
    # d has no prompt but a description written by another tool
    (folder / "d.jpg.xmp").write_bytes(render_sidecar(XmpMetadata(description="Holiday")))


@pytest.fixture
async def client(
    session: AsyncSession, tmp_path: Path, test_database: DatabaseSettings
) -> AsyncIterator[httpx2.AsyncClient]:
    await clear_catalog(session)
    root = tmp_path / "media"
    _write_folder(root / "gen")
    app = tv_api.create_app(
        ThumbnailViewerSettings(
            database=test_database,
            roots=(root,),
            cache_dir=tmp_path / "cache",
            trash_dir=tmp_path / "trash",
            upscaler=UpscalerSettings(output_dir=tmp_path / "up"),
        )
    )

    async def same_session() -> AsyncIterator[AsyncSession]:
        yield session

    app.dependency_overrides[tv_api.get_session] = same_session
    app.state.yamm.session_factory = _factory(session)
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://t") as c:
        c.root = root  # type: ignore[attr-defined]
        c.state = app.state.yamm  # type: ignore[attr-defined]
        yield c
    # queued follow-up jobs (check + thumbnails) still use the session: let them finish
    await app.state.yamm.jobs.wait_idle()


async def _wait(client: httpx2.AsyncClient, job: dict) -> dict:
    for _ in range(500):
        job = (await client.get(f"/api/catalog/jobs/{job['id']}")).json()
        if job["status"] in {"done", "failed"}:
            assert job["status"] == "done", job["error"]
            return job
        await asyncio.sleep(0.02)
    raise AssertionError("job did not finish")


async def _import(client: httpx2.AsyncClient) -> dict:
    folder = str(client.root / "gen")  # type: ignore[attr-defined]
    response = await client.post("/api/catalog/import/folder", json={"folder": folder})
    return await _wait(client, response.json())


async def _images(client: httpx2.AsyncClient, **params: object) -> dict[str, int | None]:
    page = (await client.get("/api/catalog/images", params=params)).json()
    return {i["filename"]: i["prompt_id"] for i in page["images"]}


async def test_folder_import_reads_and_links_prompts(client: httpx2.AsyncClient) -> None:
    job = await _import(client)
    assert job["result"]["imported"] == 4
    assert (job["result"]["prompts"], job["result"]["with_prompt"]) == (4, 3)

    linked = await _images(client)
    assert linked["d.jpg"] is None
    assert all(linked[n] for n in ("a.jpg", "b.png", "c.jpg"))

    page = (await client.get("/api/prompts")).json()
    assert page["total"] == 2
    groups = {g["effective"]: g for g in page["items"]}
    assert (groups[FOX]["files"], groups[FOX]["images"]) == (2, 2)
    assert len(groups[FOX]["sample_image_ids"]) == 2
    assert groups[MOUNTAIN]["cfg_scale"] == 7

    detail = (await client.get(f"/api/prompts/{linked['b.png']}")).json()
    assert detail["core"] == MOUNTAIN
    assert (detail["seed"], detail["format"], detail["images"]) == (22, "tornado", 1)
    assert detail["source_path"].endswith("b.json")
    assert (await client.get("/api/prompts/999999")).status_code == 404

    stats = (await client.get("/api/prompts/stats")).json()
    assert stats == {"files": 3, "texts": 2, "images": 3, "unlinked": 0}


async def test_unlinked_prompts_and_unreadable_files(client: httpx2.AsyncClient) -> None:
    await _import(client)
    gen: Path = client.root / "gen"  # type: ignore[attr-defined]
    # an image next to its sidecar but not in the catalog, and a sidecar without image
    Image.new("RGB", (20, 10), "red").save(gen / "e.jpg")
    (gen / "e.json").write_text(json.dumps({"filename": "e.jpg", "prompt": "an owl"}))
    (gen / "gone.json").write_text(json.dumps({"filename": "gone.png", "prompt": "a cat"}))
    job = (await client.post("/api/catalog/import/prompts", json={})).json()
    result = (await _wait(client, job))["result"]

    assert (result["unmatched"], result["failed"]) == (2, 1)
    assert result["errors"][0].endswith(
        "broken.json: invalid JSON: Expecting property name "
        "enclosed in double quotes: line 1 column 2 (char 1)"
    )
    assert (await client.get("/api/prompts/stats")).json()["unlinked"] == 2
    page = (await client.get("/api/prompts/unlinked")).json()
    assert page["total"] == 2
    assert [(Path(i["source_path"]).name, i["reason"], i["image"]) for i in page["items"]] == [
        ("e.json", "not_in_catalog", "e.jpg"),
        ("gone.json", "no_image", None),
    ]


async def test_sidecars_without_image_go_into_the_trash(
    client: httpx2.AsyncClient, tmp_path: Path
) -> None:
    await _import(client)
    gen: Path = client.root / "gen"  # type: ignore[attr-defined]
    Image.new("RGB", (20, 10), "red").save(gen / "e.jpg")
    (gen / "e.json").write_text(json.dumps({"filename": "e.jpg", "prompt": "an owl"}))
    for name in ("gone", "lost"):
        (gen / f"{name}.json").write_text(json.dumps({"filename": f"{name}.png", "prompt": name}))
    job = (await client.post("/api/catalog/import/prompts", json={})).json()
    await _wait(client, job)
    unlinked = (await client.get("/api/prompts/unlinked")).json()["items"]
    ids = {Path(i["source_path"]).name: i["id"] for i in unlinked}

    # a dry run only counts; the sidecar whose image is merely not in the catalog stays
    dry = await client.post("/api/prompts/unlinked/trash", json={"dry_run": True})
    assert dry.json() | {"trash_dir": ""} == {
        "orphans": 2, "moved": 0, "vanished": 0, "failed": {}, "kept": 1, "trash_dir": ""
    }  # fmt: skip
    assert (gen / "gone.json").is_file()

    # only the chosen ones; one that is not without image is ignored
    body = {"ids": [ids["gone.json"], ids["e.json"]]}
    one = (await client.post("/api/prompts/unlinked/trash", json=body)).json()
    assert (one["orphans"], one["moved"], one["kept"]) == (1, 1, 1)
    assert not (gen / "gone.json").exists() and (gen / "e.json").is_file()
    assert one["trash_dir"] == str(tmp_path / "trash")

    # all of them; a file already deleted on disk only loses its prompt
    (gen / "lost.json").unlink()
    rest = (await client.post("/api/prompts/unlinked/trash", json={})).json()
    assert (rest["orphans"], rest["moved"], rest["vanished"]) == (1, 0, 1)
    left = (await client.get("/api/prompts/unlinked")).json()["items"]
    assert [Path(i["source_path"]).name for i in left] == ["e.json"]


async def test_search_and_catalog_filters(client: httpx2.AsyncClient) -> None:
    await _import(client)
    found = (await client.get("/api/prompts", params={"q": "foxes"})).json()
    assert [g["effective"] for g in found["items"]] == [FOX]  # stemmed full text
    found = (await client.get("/api/prompts", params={"q": "a -fox"})).json()
    assert [g["effective"] for g in found["items"]] == [MOUNTAIN]
    # a quoted phrase is one term, whichever quotes enclose it: the words in another order
    # do not match
    for quoted in ('"snow fox"', "„snow fox“", "“snow fox”", "«snow fox»"):
        found = (await client.get("/api/prompts", params={"q": quoted})).json()
        assert found["total"] == 0, quoted
    found = (await client.get("/api/prompts", params={"q": "„red fox“"})).json()
    assert [g["effective"] for g in found["items"]] == [FOX]

    assert set(await _images(client, prompt="fox snow")) == {"a.jpg", "c.jpg"}
    assert set(await _images(client, prompt='"steep mountain"')) == {"b.png"}
    assert set(await _images(client, prompt="„mountain steep“")) == set()
    assert set(await _images(client, has_prompt=False)) == {"d.jpg"}
    fox_hash = (await client.get("/api/prompts", params={"q": "fox"})).json()["items"][0][
        "effective_hash"
    ]
    assert set(await _images(client, prompt_hash=fox_hash)) == {"a.jpg", "c.jpg"}


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("fox", [("", "fox", "")]),
        (
            'red "snow fox" -cat or dog',
            [
                ("", "red", ' "snow fox" -cat or dog'),
                ("red ", "snow fox", " -cat or dog"),
                ('red "snow fox" -cat or ', "dog", ""),
            ],
        ),
        ('-"a b" (fox),', [('-"a b" (', "fox", "),")]),
        ('"unclosed', [("", "unclosed", "")]),
    ],
)
def test_search_terms(query: str, expected: list[tuple[str, str, str]]) -> None:
    assert search_terms(query) == expected


async def test_search_finds_the_synonyms_of_a_tag(client: httpx2.AsyncClient) -> None:
    # tags first: the import's follow-up jobs share the test session afterwards
    tree = (await client.post("/api/catalog/tags", json={"path": "Tiere|Fuchs"})).json()
    fuchs = next(t["id"] for t in tree if t["path"] == "Tiere|Fuchs")
    await client.put(f"/api/catalog/tags/{fuchs}/synonyms", json={"synonyms": ["fox", "Vixen"]})
    tree = (await client.post("/api/catalog/tags", json={"path": "Berg"})).json()
    berg = next(t["id"] for t in tree if t["path"] == "Berg")
    await client.put(f"/api/catalog/tags/{berg}/synonyms", json={"synonyms": ["steep mountain"]})
    await _import(client)

    async def search(q: str) -> list[str]:
        found = (await client.get("/api/prompts", params={"q": q})).json()
        return sorted(g["effective"] for g in found["items"])

    assert await search("Fuchs") == [FOX]  # the tag name finds its synonym
    assert await search("vixen snow") == [FOX]  # a synonym finds the others
    assert await search("FUCHS -snow") == []  # the other terms still count
    assert await search("Berg") == [MOUNTAIN]  # a phrase as synonym
    assert await search('"Steep Mountain"') == [MOUNTAIN]
    assert await search("Fuchs or Berg") == sorted([FOX, MOUNTAIN])
    assert await search("a -Fuchs") == sorted([FOX, MOUNTAIN])  # excluded: not widened
    assert await search("Wolf") == []
    assert set(await _images(client, prompt="Fuchs")) == {"a.jpg", "c.jpg"}
    assert set(await _images(client, prompt="Berg")) == {"b.png"}


async def test_favorites_survive_reimport_of_changed_files(client: httpx2.AsyncClient) -> None:
    await _import(client)
    fox = (await client.get("/api/prompts", params={"q": "fox"})).json()["items"][0]
    response = await client.put(f"/api/prompts/favorites/{fox['effective_hash']}")
    assert response.json() == {"effective_hash": fox["effective_hash"], "favorite": True}
    assert (await client.put("/api/prompts/favorites/unknown")).status_code == 404

    sidecar = client.root / "gen" / "b.json"  # type: ignore[attr-defined]
    sidecar.write_text(json.dumps({"filename": "b.png", "prompt": "a lake", "seed": "1"}))
    job = await client.post("/api/catalog/import/prompts", json={})
    result = (await _wait(client, job.json()))["result"]
    assert (result["new"], result["updated"], result["unchanged"]) == (0, 1, 2)
    assert (result["ignored"], result["failed"], result["linked"]) == (1, 1, 3)

    favorites = (await client.get("/api/prompts", params={"favorites": True})).json()
    assert [g["effective"] for g in favorites["items"]] == [FOX]
    assert set(await _images(client, prompt="lake")) == {"b.png"}

    await client.delete(f"/api/prompts/favorites/{fox['effective_hash']}")
    assert (await client.get("/api/prompts", params={"favorites": True})).json()["total"] == 0


async def test_prompt_import_rejects_folders_outside_the_roots(
    client: httpx2.AsyncClient, tmp_path: Path
) -> None:
    response = await client.post("/api/catalog/import/prompts", json={"folder": str(tmp_path)})
    assert response.status_code == 403


async def test_exports_carry_the_prompt(client: httpx2.AsyncClient) -> None:
    await _import(client)
    exported = (await client.post("/api/catalog/export/json", json={"filter": {}})).json()
    by_name = {i["filename"]: i for i in exported["images"]}
    assert by_name["b.png"]["prompt"]["effective"] == MOUNTAIN
    assert by_name["b.png"]["prompt"]["seed"] == 22
    assert by_name["d.jpg"]["prompt"] is None

    job = await client.post("/api/catalog/export/xmp", json={"filter": {}})
    await _wait(client, job.json())
    folder = client.root / "gen"  # type: ignore[attr-defined]
    meta_a = read_sidecar(folder / "a.jpg")
    assert meta_a is not None and meta_a.description == FOX
    meta_d = read_sidecar(folder / "d.jpg")
    assert meta_d is not None and meta_d.description == "Holiday"  # kept


def _write_tornado_set(set_dir: Path) -> None:
    """A Tornado export set: JPEG, PNG and WebP of each image, prompts in ``mdata/.json``."""
    for fmt, ext in (("JPEG", "jpeg"), ("PNG", "png"), ("WEBP", "webp")):
        folder = set_dir / "img" / f".{ext}"
        folder.mkdir(parents=True)
        for name in ("t1", "t2"):
            Image.new("RGB", (20, 10), "green").save(folder / f"{name}.{ext}", fmt)
    # t3 exists as PNG and WebP only: the PNG goes into the catalog
    Image.new("RGB", (20, 10), "green").save(set_dir / "img" / ".png" / "t3.png")
    Image.new("RGB", (20, 10), "green").save(set_dir / "img" / ".webp" / "t3.webp", "WEBP")
    meta = set_dir / "mdata" / ".json"
    meta.mkdir(parents=True)
    for name, seed in (("t1", 1), ("t2", 2), ("t3", 3), ("t4", 4)):
        (meta / f"{name}.json").write_text(
            json.dumps({"filename": name, "prompt": FOX, "seed": str(seed)})
        )


async def test_tornado_export_set(client: httpx2.AsyncClient, session: AsyncSession) -> None:
    set_dir: Path = client.root / "Tornado_Img(6)"  # type: ignore[attr-defined]
    _write_tornado_set(set_dir)
    # a variant imported before the import skipped them, and the JPEG of t2 only
    for path in (set_dir / "img/.png/t1.png", set_dir / "img/.jpeg/t2.jpeg"):
        session.add(
            CatalogImage(
                path=str(path), source_path="", folder=str(path.parent), filename=path.name
            )
        )
    await session.flush()
    response = await client.post("/api/catalog/import/folder", json={"folder": str(set_dir)})
    result = (await _wait(client, response.json()))["result"]
    assert (result["imported"], result["variants"], result["variants_removed"]) == (2, 5, 1)
    assert (result["prompts"], result["with_prompt"]) == (4, 3)

    page = (await client.get("/api/catalog/images")).json()
    images = {i["filename"]: i for i in page["images"]}
    assert sorted(images) == ["t1.jpeg", "t2.jpeg", "t3.png"]
    assert all(i["prompt_id"] for i in images.values())
    assert [Path(v).name for v in images["t1.jpeg"]["variants"]] == ["t1.png", "t1.webp"]
    assert [Path(v).name for v in images["t3.png"]["variants"]] == ["t3.webp"]

    # reading the prompts of all catalog folders finds the set's sidecars too
    job = (await client.post("/api/catalog/import/prompts", json={})).json()
    again = (await _wait(client, job))["result"]
    assert (again["linked"], again["unmatched"]) == (3, 1)
    unlinked = (await client.get("/api/prompts/unlinked")).json()["items"]
    assert [(Path(i["source_path"]).name, i["reason"]) for i in unlinked] == [
        ("t4.json", "no_image")
    ]


async def test_a_photo_catalog_reads_no_sidecars(client: httpx2.AsyncClient) -> None:
    state = client.state  # type: ignore[attr-defined]
    state.context.catalog = replace(state.catalog, kind=CatalogKind.PHOTO)
    job = await _import(client)
    assert job["result"]["imported"] == 4
    assert (job["result"]["prompts"], job["result"]["with_prompt"]) == (0, 0)
    assert set((await _images(client)).values()) == {None}

    refused = await client.post("/api/catalog/import/prompts", json={})
    assert refused.status_code == 403
    assert "(Fotografie) does not offer prompts (catalog type)" in refused.json()["detail"]
    assert (await client.put(f"/api/prompts/favorites/{'0' * 40}")).status_code == 403
    # reading stays allowed: no saved filter and no open link breaks
    assert (await client.get("/api/prompts")).status_code == 200
    page = await client.post("/api/catalog/images", json={"filter": {"has_prompt": True}})
    assert page.status_code == 200 and page.json()["images"] == []

    # back to mixed: the sidecars are read again
    state.context.catalog = replace(state.catalog, kind=CatalogKind.MIXED)
    job = await _wait(client, (await client.post("/api/catalog/import/prompts", json={})).json())
    assert sum(p is not None for p in (await _images(client)).values()) == 3
