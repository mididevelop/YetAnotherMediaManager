# ruff: noqa: F401, F811  (fixtures imported from test_tag_suggestions)
"""Topic clusters: k-means on the SigLIP vectors, names from tags, the catalog filter.

Images 1-4 are red (channel 0), 5-7 blue (channel 2), image 8 is not analysed.
"""

import numpy as np
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from tests.fakes import FakeEncoder
from yamm.apps.semantic_search.clusters import MIN_SIZE, default_count, keep_names, kmeans
from yamm.apps.semantic_search.models import ImageCluster, ImageClusterMember
from yamm.apps.thumbnail_viewer.models import CatalogImage

from .test_tag_suggestions import client_for, ids


def test_kmeans_finds_two_clouds_and_drops_tiny_clusters() -> None:
    rng = np.random.default_rng(3)
    a = np.eye(16)[0] + rng.normal(0, 0.05, (30, 16))
    b = np.eye(16)[5] + rng.normal(0, 0.05, (20, 16))
    found = kmeans(np.vstack([a, b]), 2)
    assert [len(members) for members, _ in found.groups] == [30, 20]
    assert len(set(found.labels[:30])) == 1 and len(set(found.labels[30:])) == 1
    assert found.labels[0] != found.labels[-1]
    # a cluster below the minimum is left out; its images stay unassigned
    odd = kmeans(np.vstack([a, np.eye(16)[9][None, :]]), 2)
    assert [len(members) for members, _ in odd.groups] == [30] and odd.labels[-1] == -1
    assert MIN_SIZE > 1


def test_the_default_count_follows_the_catalog() -> None:
    assert default_count(10) == 4 and default_count(800) == 20 and default_count(10**6) == 60


def test_names_given_by_hand_pass_to_the_cluster_with_mostly_their_images() -> None:
    old = [("Strand", {1, 2, 3, 4}), ("Berge", {5, 6, 7}), ("Wald", {8, 9})]
    new = {10: [1, 2, 3], 11: [5, 6, 7, 8, 9, 20], 12: [8, 9, 21]}
    # Strand: 3 of 4 shared; Berge: 3 of 6 (just enough); Wald: 2 of 3 beats 2 of 6
    assert keep_names(old, new) == {10: "Strand", 11: "Berge", 12: "Wald"}
    # too little overlap: the name is gone; each name goes to one cluster only
    assert keep_names([("Strand", {1, 2, 3, 4})], {10: [1], 11: [2, 3, 30, 31, 32]}) == {}
    assert keep_names([("A", {1, 2})], {10: [1, 2], 11: [1, 2, 3]}) == {10: "A"}


async def test_rebuild_names_and_filter(session: AsyncSession, ids, client_for) -> None:
    async with client_for(lambda _: FakeEncoder()) as client:
        assert (await client.get("/api/search/clusters")).json()["clusters"] == []
        response = await client.post("/api/search/clusters", json={"count": 2})
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["analysed"] == 7
        red, blue = body["clusters"]  # biggest first
        assert (red["size"], blue["size"]) == (4, 3)
        assert red["name"] == "Rot · Farbe" and blue["name"] == "Blau"
        assert red["cover_id"] in {ids[n] for n in (1, 2, 3, 4)}

        members = (
            await session.execute(
                select(ImageClusterMember.image_id, ImageClusterMember.cluster_id)
            )
        ).all()
        assert {i for i, c in members if c == blue["id"]} == {ids[5], ids[6], ids[7]}

        # the catalog filter shows exactly the images of a topic
        listed = (await client.get("/api/catalog/images", params={"cluster": blue["id"]})).json()
        assert {i["id"] for i in listed["images"]} == {ids[5], ids[6], ids[7]}

        # a rebuild replaces the topics
        again = (await client.post("/api/search/clusters", json={"count": 3})).json()
        assert sum(c["size"] for c in again["clusters"]) <= 7
        assert not {c["id"] for c in again["clusters"]} & {red["id"], blue["id"]}
        assert (await client.post("/api/search/clusters", json={"count": 1})).status_code == 422


async def test_rename_survives_a_rebuild(session: AsyncSession, ids, client_for) -> None:
    async with client_for(lambda _: FakeEncoder()) as client:
        red, blue = (await client.post("/api/search/clusters", json={"count": 2})).json()[
            "clusters"
        ]
        assert not red["renamed"]
        response = await client.patch(
            f"/api/search/clusters/{red['id']}", json={"name": "  Rote   Sachen "}
        )
        assert response.status_code == 200, response.text
        assert response.json()["name"] == "Rote Sachen" and response.json()["renamed"]
        assert (
            await client.patch("/api/search/clusters/999999", json={"name": "x"})
        ).status_code == 404

        # the same images again: the new red topic keeps the name, blue is named from tags
        again = (await client.post("/api/search/clusters", json={"count": 2})).json()["clusters"]
        assert [(c["name"], c["renamed"]) for c in again] == [
            ("Rote Sachen", True),
            ("Blau", False),
        ]

        # blank: named from the tags again
        reset = (
            await client.patch(f"/api/search/clusters/{again[0]['id']}", json={"name": " "})
        ).json()
        assert (reset["name"], reset["renamed"]) == ("Rot · Farbe", False)
        stored = await session.scalar(
            select(ImageCluster.renamed).where(ImageCluster.id == again[0]["id"])
        )
        assert stored is False


async def test_tag_a_topic(session: AsyncSession, ids, client_for) -> None:
    async with client_for(lambda _: FakeEncoder()) as client:
        _, blue = (await client.post("/api/search/clusters", json={"count": 2})).json()["clusters"]
        url = f"/api/search/clusters/{blue['id']}/tag"
        response = await client.post(url, json={"path": "Thema | Blaues"})
        assert response.status_code == 200, response.text
        assert response.json() == {"path": "Thema|Blaues", "added": 3}
        # again: nothing new; the tag is in the tree and on exactly the topic's images
        assert (await client.post(url, json={"path": "Thema|Blaues"})).json()["added"] == 0
        listed = (await client.get("/api/catalog/images", params={"tags": "Thema|Blaues"})).json()
        assert {i["id"] for i in listed["images"]} == {ids[5], ids[6], ids[7]}
        tree = (await client.get("/api/catalog/tags")).json()
        assert any(t["path"] == "Thema|Blaues" for t in tree)

        bad = await client.post(url, json={"path": "darktable|x"})
        assert bad.status_code == 422
        missing = await client.post("/api/search/clusters/999999/tag", json={"path": "x"})
        assert missing.status_code == 404


async def test_a_long_list_of_files_is_filtered_by_post(ids, client_for) -> None:
    """Showing many files (e.g. the taste profile's 1000) must not hit the URL size limit."""
    async with client_for(lambda _: FakeEncoder()) as client:
        listed = (await client.get("/api/catalog/images", params={"limit": 500})).json()
        wanted = {i["path"]: i["id"] for i in listed["images"] if i["id"] in {ids[1], ids[5]}}
        filler = [f"/media/bilder/2024/05_Urlaub/IMG_{n:05d}_bearbeitet.jpeg" for n in range(1000)]
        body = {"paths": [*wanted, *filler], "rejected": True, "missing": "show"}

        page = await client.post(
            "/api/catalog/images", json={"filter": body, "order": "name", "limit": 50}
        )
        assert page.status_code == 200, page.text
        assert page.json()["total"] == 2
        assert {i["id"] for i in page.json()["images"]} == set(wanted.values())
        later = await client.post(
            "/api/catalog/images", json={"filter": body, "offset": 1, "count": False}
        )
        assert later.json()["total"] is None and len(later.json()["images"]) == 1

        found = (await client.post("/api/catalog/images/ids", json=body)).json()
        assert set(found["ids"]) == set(wanted.values())

        semantic = await client.post(
            "/api/catalog/images/semantic", json={"filter": body, "like": ids[1]}
        )
        assert semantic.status_code == 200, semantic.text
        assert {i["id"] for i in semantic.json()["images"]} == {ids[5]}
        neither = await client.post("/api/catalog/images/semantic", json={"filter": body})
        assert neither.status_code == 422
        bad = await client.post("/api/catalog/images", json={"order": "random"})
        assert bad.status_code == 422


async def test_the_filter_decides_which_images_are_grouped(
    session: AsyncSession, ids, client_for
) -> None:
    """Rejected images stay out, a filter narrows; too few images keep the old topics."""
    url = "/api/search/clusters"

    async def members() -> set[int]:
        return set(await session.scalars(select(ImageClusterMember.image_id)))

    async with client_for(lambda _: FakeEncoder()) as client:
        await session.execute(
            update(CatalogImage).where(CatalogImage.id == ids[1]).values(rejected=True)
        )
        await session.execute(
            update(CatalogImage)
            .where(CatalogImage.id.in_([ids[5], ids[6], ids[7]]))
            .values(rating=4)
        )
        assert (await client.post(url, json={"count": 2})).status_code == 200
        assert await members() == {ids[n] for n in (2, 3, 4, 5, 6, 7)}

        rated = await client.post(url, json={"count": 2, "filter": {"min_rating": 3}})
        assert rated.status_code == 200, rated.text
        stored = await members()
        assert stored == {ids[5], ids[6], ids[7]}  # one topic: two could not be filled

        for too_narrow in ({"min_rating": 5}, {"tags": ["gibt|es nicht"]}, {"missing": "only"}):
            refused = await client.post(url, json={"filter": too_narrow})
            assert refused.status_code == 422 and "Zu wenige" in refused.json()["detail"]
        assert await members() == stored
