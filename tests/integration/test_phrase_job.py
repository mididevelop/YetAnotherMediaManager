"""The job encoding the prompt phrases: queued by the analysis, letting others go first."""

import asyncio
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import asynccontextmanager
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from tests.fakes import FakeEncoder
from yamm.apps.semantic_search import analysis, coverage, variant_fit
from yamm.apps.semantic_search.analysis import PHRASE_ANALYSIS, SemanticSearch
from yamm.apps.semantic_search.models import PromptPhraseEmbedding
from yamm.apps.semantic_search.settings import SearchSettings
from yamm.apps.semantic_search.variant_fit import VariantImage
from yamm.apps.thumbnail_viewer.darktable_import import DarktableData
from yamm.apps.thumbnail_viewer.jobs_api import Summary, summarise
from yamm.apps.thumbnail_viewer.models import CatalogImage
from yamm.shared.jobs import JobRunner, JobStatus

from .catalog_data import load_catalog
from .test_catalog import _img
from .test_prompt_insights import _prompt


async def _until(predicate: Callable[[], bool]) -> None:
    async with asyncio.timeout(10):
        while not predicate():
            await asyncio.sleep(0.005)


async def _stored(session: AsyncSession) -> int:
    return await session.scalar(select(func.count()).select_from(PromptPhraseEmbedding)) or 0


@pytest.fixture
async def image_id(session: AsyncSession) -> int:
    await load_catalog(session, DarktableData([_img(1, "/pics")], [], []))
    found = await session.scalar(select(CatalogImage.id))
    assert found is not None
    return found


@pytest.fixture
def search(session: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> SemanticSearch:
    monkeypatch.setattr(analysis, "PAUSE_POLL", 0.005)
    monkeypatch.setattr(coverage, "PHRASE_BATCH", 1)

    @asynccontextmanager
    async def factory() -> AsyncIterator[AsyncSession]:
        yield session

    return SemanticSearch(factory, JobRunner(), SearchSettings(), lambda _: FakeEncoder())  # type: ignore[arg-type]


async def test_the_analysis_queues_the_phrases_only_with_prompts(
    session: AsyncSession, image_id: int, search: SemanticSearch
) -> None:
    search.submit_analysis()
    await search.jobs.wait_idle()
    assert search.phrase_jobs.list() == []

    await _prompt(session, "red dress, wide sky", [image_id])
    done = search.submit_analysis()
    await search.jobs.wait_idle()
    await search.phrase_jobs.wait_idle()
    assert done.status == JobStatus.DONE, done.error
    (job,) = search.phrase_jobs.list()
    assert (job.kind, job.status) == (PHRASE_ANALYSIS, JobStatus.DONE), job.error
    _, result = job.snapshot()
    assert result == {"phrases": 2, "reused": 0, "encoded": 2, "variants": 0}
    assert await _stored(session) == 2


async def test_the_variant_texts_count_anew_and_pause(
    session: AsyncSession, image_id: int, search: SemanticSearch, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _prompt(session, "red dress, wide sky, old gate", [image_id])
    images = [VariantImage(image_id, [], text) for text in ("a red dress", "a blue dress")]

    async def variant_images(*_: object) -> list[VariantImage]:
        return images

    monkeypatch.setattr(variant_fit, "variant_images", variant_images)
    monkeypatch.setattr(variant_fit, "TEXT_BATCH", 1)
    release = asyncio.Event()
    encode = FakeEncoder.encode_texts
    seen: list[Summary] = []
    loop = asyncio.get_running_loop()

    async def _submit() -> None:
        search.jobs.submit("duplicate_analysis", {}, release.wait)

    def encode_texts(self: FakeEncoder, texts: Sequence[str]) -> Any:
        if job.progress.phase == "variants":
            seen.append(summarise(job.snapshot()[0]))
            if len(seen) == 1:  # another analysis arrives during the first batch
                asyncio.run_coroutine_threadsafe(_submit(), loop).result(5)
        return encode(self, texts)

    monkeypatch.setattr(FakeEncoder, "encode_texts", encode_texts)
    job = search.submit_phrases()
    await _until(lambda: job.progress.phase == "paused")
    await asyncio.sleep(0.05)
    assert len(seen) == 1 and job.progress.encoded == 1  # stored, nothing more started
    release.set()
    await search.phrase_jobs.wait_idle()
    assert job.status == JobStatus.DONE, job.error
    assert [(s.done, s.total, s.phase) for s in seen] == [(0, 2, "variants"), (1, 2, "variants")]
    assert seen[0].eta_seconds is None and seen[1].eta_seconds is not None
    progress, result = job.snapshot()
    summary = summarise(progress)
    assert (summary.done, summary.total, summary.eta_seconds) == (2, 2, 0.0)
    assert result == {"phrases": 3, "reused": 0, "encoded": 3, "variants": 2}


async def test_phrases_pause_for_an_analysis_and_go_on(
    session: AsyncSession, image_id: int, search: SemanticSearch, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _prompt(session, "red dress, wide sky, old gate", [image_id])
    release = asyncio.Event()
    encode = FakeEncoder.encode_texts
    calls: list[Sequence[str]] = []

    async def other() -> None:
        await release.wait()

    loop = asyncio.get_running_loop()

    def encode_texts(self: FakeEncoder, texts: Sequence[str]) -> Any:
        calls.append(texts)
        if len(calls) == 1:  # another analysis arrives during the first batch
            asyncio.run_coroutine_threadsafe(_submit(), loop).result(5)
        return encode(self, texts)

    async def _submit() -> None:
        search.jobs.submit("duplicate_analysis", {}, other)

    monkeypatch.setattr(FakeEncoder, "encode_texts", encode_texts)
    job = search.submit_phrases()
    await _until(lambda: job.progress.phase == "paused")
    await asyncio.sleep(0.05)
    assert len(calls) == 1 and job.progress.encoded == 1  # stored, nothing more started
    release.set()
    await search.phrase_jobs.wait_idle()
    assert job.status == JobStatus.DONE, job.error
    assert await _stored(session) == 3


async def test_a_paused_job_can_be_cancelled_and_resumed(
    session: AsyncSession, image_id: int, search: SemanticSearch
) -> None:
    await _prompt(session, "red dress", [image_id])
    release = asyncio.Event()

    async def other() -> None:
        await release.wait()

    search.jobs.submit("duplicate_analysis", {}, other)
    job = search.submit_phrases()
    await _until(lambda: job.progress.phase == "paused")
    assert search.phrase_jobs.cancel(job.id)
    await search.phrase_jobs.wait_idle()
    assert job.status == JobStatus.CANCELLED and await _stored(session) == 0

    release.set()
    await search.jobs.wait_idle()
    work = search.phrase_resumers()[PHRASE_ANALYSIS](job)
    assert work is not None
    await work()
    assert await _stored(session) == 1
