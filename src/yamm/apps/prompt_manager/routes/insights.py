# The session parameter type (``Annotated[..., Depends(arg)]``) is built from the host's
# dependency at runtime, so it is no static type alias.
# pyright: reportInvalidTypeForm=false
"""Evaluation of the prompts: generator settings, families, files of texts, phrases."""

from typing import Annotated

from fastapi import APIRouter, Query

from yamm.apps.prompt_manager.family_queries import prompt_families, prompt_files
from yamm.apps.prompt_manager.insights import MIN_SIDE, Dimension, generator_stats, phrase_stats
from yamm.apps.prompt_manager.schemas import (
    ChangeOut,
    FamilyMemberOut,
    FamilyOut,
    FamilyPageOut,
    GeneratorStatsOut,
    PhraseOut,
    PhrasesOut,
    PromptFilesIn,
    PromptFilesOut,
    SettingStatsOut,
)


def add_insight_routes(router: APIRouter, session_dep: object) -> None:
    """Add the routes of generator statistics, prompt families, files of texts, phrases."""

    @router.get("/generators")
    async def generators(session: session_dep) -> GeneratorStatsOut:
        """Per model, sampler, steps and CFG scale: images, ratings and rejects."""
        found = await generator_stats(session)

        def out(dimension: Dimension) -> list[SettingStatsOut]:
            return [
                SettingStatsOut.model_validate(s, from_attributes=True)
                for s in found.settings[dimension]
            ]

        return GeneratorStatsOut(
            images=found.images,
            model=out(Dimension.MODEL),
            sampler=out(Dimension.SAMPLER),
            steps=out(Dimension.STEPS),
            cfg=out(Dimension.CFG),
        )

    @router.get("/families")
    async def families(
        session: session_dep,
        limit: Annotated[int, Query(ge=1, le=100)] = 20,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> FamilyPageOut:
        """Prompt texts differing in a few places, grouped; the most images first."""
        page = await prompt_families(session, offset, limit)
        return FamilyPageOut(
            total=page.total,
            texts=page.texts,
            offset=offset,
            families=[
                FamilyOut(
                    images=f.images,
                    members=[
                        FamilyMemberOut(
                            effective_hash=m.effective_hash,
                            text=m.text,
                            images=m.images,
                            rated=m.rated,
                            mean_rating=m.mean_rating,
                            rejected=m.rejected,
                            changes=[ChangeOut(before=c.before, after=c.after) for c in m.changes],
                            sample_image_ids=m.sample_image_ids,
                        )
                        for m in f.members
                    ],
                )
                for f in page.families
            ],
        )

    @router.post("/files")
    async def files(body: PromptFilesIn, session: session_dep) -> PromptFilesOut:
        """Return the files of the present images of these prompt texts (at most 5000)."""
        return PromptFilesOut(paths=await prompt_files(session, body.hashes))

    @router.get("/phrases")
    async def phrases(session: session_dep) -> PhrasesOut:
        """Prompt phrases occurring clearly more often with good or with rejected images."""
        found = await phrase_stats(session)
        return PhrasesOut(
            good=found.good,
            rejected=found.rejected,
            ready=found.ready,
            needed=MIN_SIDE,
            favoured=[PhraseOut.model_validate(p, from_attributes=True) for p in found.favoured],
            avoided=[PhraseOut.model_validate(p, from_attributes=True) for p in found.avoided],
        )
