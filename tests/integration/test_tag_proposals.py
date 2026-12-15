# ruff: noqa: F401, F811  (fixtures imported from test_captions)
"""Tags the vision-language model chooses from the catalog's tags, shown as suggestions.

The fake captioner picks the offered tag named like the dominant colour of an image.
"""

from dataclasses import replace

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from tests.fakes import FakeCaptioner
from yamm.apps.captioner.models import TagProposal
from yamm.apps.captioner.tagging import candidate_tags, parse_choice
from yamm.apps.thumbnail_viewer.models import CatalogTag
from yamm.apps.thumbnail_viewer.tagging import assign_tags, ensure_tags
from yamm.shared.catalog_profile import CatalogKind

from .test_captions import _client, ids, make_app


async def _tag_ids(session: AsyncSession, ids) -> dict[str, int]:
    """Tag the missing image with the colour tags (so they count as used)."""
    await ensure_tags(session, ["Farbe|Rot", "Farbe|Blau"])
    found = dict((await session.execute(select(CatalogTag.path, CatalogTag.id))).all())
    await assign_tags(session, [ids["gone.jpg"]], ["Farbe|Rot", "Farbe|Blau"])
    return found


def test_parse_choice_keeps_only_offered_names() -> None:
    offered = {"Farbe > Rot": 1, "Farbe > Blau": 2, "Urlaub": 3}
    assert parse_choice("farbe > rot; Urlaub; Erfunden;\n- Farbe > Rot", offered) == [1, 3]
    assert parse_choice("keine", offered) == []


async def test_candidates_are_the_used_user_tags(session: AsyncSession, ids) -> None:
    await _tag_ids(session, ids)
    assert set(await candidate_tags(session)) == {"Farbe", "Farbe > Rot", "Farbe > Blau"}
    assert list(await candidate_tags(session, limit=1)) == ["Farbe"]


async def test_proposals_show_up_as_suggestions(session: AsyncSession, ids, make_app) -> None:
    tags = await _tag_ids(session, ids)
    app = make_app(lambda _: FakeCaptioner())
    async with _client(app) as client:
        response = await client.post(
            "/api/captions/tags", json={"image_ids": [ids["red.jpg"], ids["blue.jpg"]]}
        )
        assert response.status_code == 202, response.text
        await app.state.yamm.captions.jobs.wait_idle()
        job = (await client.get(f"/api/captions/jobs/{response.json()['id']}")).json()
        assert job["status"] == "done" and job["result"]["written"] == 2

        rows = (await session.execute(select(TagProposal.image_id, TagProposal.tag_id))).all()
        assert set(rows) == {
            (ids["red.jpg"], tags["Farbe|Rot"]),
            (ids["blue.jpg"], tags["Farbe|Blau"]),
        }

        # proposals appear without the images being analysed for the search by content
        found = (
            await client.post(
                "/api/search/tag-suggestions/per-image",
                json={"image_ids": [ids["red.jpg"], ids["blue.jpg"]]},
            )
        ).json()["images"]
        assert [(s["path"], s["vlm"]) for s in found[str(ids["red.jpg"])]] == [("Farbe|Rot", True)]
        assert [s["path"] for s in found[str(ids["blue.jpg"])]] == ["Farbe|Blau"]

        single = (
            await client.post("/api/search/tag-suggestions", json={"image_ids": [ids["red.jpg"]]})
        ).json()
        assert [(s["path"], s["vlm"]) for s in single["suggestions"]] == [("Farbe|Rot", True)]

        # a catalog type without the model does not show its proposals
        state = app.state.yamm
        kind = state.catalog.kind
        state.context.catalog = replace(state.catalog, kind=CatalogKind.DIGITAL_ART)
        hidden = (
            await client.post("/api/search/tag-suggestions", json={"image_ids": [ids["red.jpg"]]})
        ).json()
        assert hidden["suggestions"] == []
        hidden = (
            await client.post(
                "/api/search/tag-suggestions/per-image", json={"image_ids": [ids["red.jpg"]]}
            )
        ).json()
        assert hidden["images"] == {}
        state.context.catalog = replace(state.catalog, kind=kind)

        # a tag the image has is not proposed again
        await assign_tags(session, [ids["red.jpg"]], ["Farbe|Rot"])
        again = (
            await client.post("/api/search/tag-suggestions", json={"image_ids": [ids["red.jpg"]]})
        ).json()
        assert again["suggestions"] == []


async def test_a_run_without_overwrite_keeps_proposals(
    session: AsyncSession, ids, make_app
) -> None:
    await _tag_ids(session, ids)
    app = make_app(lambda _: FakeCaptioner())
    async with _client(app) as client:
        body = {"image_ids": [ids["red.jpg"], ids["gone.jpg"]], "overwrite": False}
        for expected in (1, 0):
            response = await client.post("/api/captions/tags", json=body)
            await app.state.yamm.captions.jobs.wait_idle()
            job = (await client.get(f"/api/captions/jobs/{response.json()['id']}")).json()
            assert job["result"]["written"] == expected
            # the second time: the red image has proposals, the missing one never counts
            assert job["result"]["skipped"] == (1 if expected else 2)
