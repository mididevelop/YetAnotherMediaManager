"""Analysis job of the semantic search: encode the catalog images without an embedding.

The encoder is loaded lazily on first use, so the hosting app starts without the
``clip`` extra. Jobs run on the duplicate finder's queue: both analyses keep the CPU
busy, one after the other is faster than both at once.

The phrases of the prompts (:mod:`yamm.apps.semantic_search.coverage`) are encoded by a
job of their own, queued by each analysis: the first run takes hours in a catalog with
many prompts. It has its own queue and lets the analyses go first: between two batches it
waits while one of them is queued or running.
"""

import asyncio
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from itertools import batched
from pathlib import Path

from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from yamm.apps.duplicate_finder.api import ThumbnailInput
from yamm.apps.duplicate_finder.schemas import AnalysisResultOut
from yamm.apps.duplicate_finder.service import ScanProgress
from yamm.apps.prompt_manager.models import PromptImage
from yamm.apps.semantic_search.coverage import encode_phrases
from yamm.apps.semantic_search.encoder import ImageTextEncoder, SiglipEncoder, clip_installed
from yamm.apps.semantic_search.prompt_fit import encode_prompts
from yamm.apps.semantic_search.service import (
    CatalogFile,
    SourceFile,
    catalog_files,
    encode_outdated,
)
from yamm.apps.semantic_search.settings import SearchSettings
from yamm.apps.semantic_search.variant_fit import encode_variant_texts
from yamm.apps.thumbnail_viewer.thumbnail_cache import image_thumbnail
from yamm.shared.jobs import ACTIVE, CancelToken, Job, JobRunner, JobStatus, Resumer, Work

#: job kind of analysing catalog images for the semantic search
CLIP_ANALYSIS = "clip_analysis"
#: job kind of encoding the phrases of the prompts (prompt coverage)
PHRASE_ANALYSIS = "phrase_analysis"
#: seconds between two looks whether the analyses the phrases wait for are done
PAUSE_POLL = 1.0

type EncoderFactory = Callable[[SearchSettings], ImageTextEncoder]

CLIP_MISSING = "CLIP dependencies missing, run: uv sync --extra clip"
#: texts encoded together
TEXT_BATCH = 64


@dataclass(frozen=True, slots=True)
class PhraseResult:
    """Outcome of a phrase job."""

    #: phrases of all prompts
    phrases: int
    reused: int
    encoded: int
    #: prompt texts with the alternatives their images show, newly encoded
    variants: int


def default_encoder_factory(settings: SearchSettings) -> ImageTextEncoder:
    """Load the SigLIP model of ``settings`` (requires ``uv sync --extra clip``)."""
    if not clip_installed():
        raise RuntimeError(CLIP_MISSING)
    return SiglipEncoder(settings.model, settings.model_dir)


def thumbnail_source(thumbnails: ThumbnailInput) -> SourceFile:
    """Read the cached thumbnail of each file (rendered if missing; blocking)."""

    def read(file: CatalogFile) -> Path:
        return image_thumbnail(
            file.path,
            thumbnails.cache_dir,
            thumbnails.database,
            file.image_ids[0],
            thumbnails.size,
            file.companion,
            file.poster,
        ).path

    return read


class SemanticSearch:
    """Long-lived state of the semantic search: the lazily loaded encoder and its jobs."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        jobs: JobRunner,
        settings: SearchSettings,
        encoder_factory: EncoderFactory = default_encoder_factory,
        thumbnails: ThumbnailInput | None = None,
        phrase_jobs: JobRunner | None = None,
    ) -> None:
        """Keep the collaborators (no I/O happens here).

        ``jobs`` is the queue of the analyses, ``phrase_jobs`` that of the prompt phrases.
        With ``thumbnails`` the images' cached thumbnails are read instead of the files
        (the model works on 224 px anyway).
        """
        self.session_factory = session_factory
        self.jobs = jobs
        self.phrase_jobs = phrase_jobs if phrase_jobs is not None else JobRunner()
        self.settings = settings
        self.thumbnails = thumbnails
        self._encoder_factory = encoder_factory
        self._encoder: ImageTextEncoder | None = None
        self._encoder_lock = asyncio.Lock()
        #: vectors of texts encoded for the tag suggestions (tag names change rarely)
        self._text_vectors: dict[str, list[float]] = {}

    async def encoder(self) -> ImageTextEncoder:
        """Return the encoder, loading the model on first use."""
        async with self._encoder_lock:
            if self._encoder is None:
                self._encoder = await asyncio.to_thread(self._encoder_factory, self.settings)
            return self._encoder

    async def encode_text(self, text: str) -> list[float]:
        """Return the vector of a search text (loads the model on first use)."""
        encoder = await self.encoder()
        return await asyncio.to_thread(encoder.encode_text, text)

    async def encode_texts(self, texts: Sequence[str]) -> list[list[float]]:
        """Return the vectors of ``texts``, e.g. tag names; known ones come from a cache."""
        missing = list(dict.fromkeys(t for t in texts if t not in self._text_vectors))
        if missing:
            encoder = await self.encoder()
            for batch in batched(missing, TEXT_BATCH, strict=False):
                vectors = await asyncio.to_thread(encoder.encode_texts, batch)
                self._text_vectors.update(zip(batch, vectors, strict=True))
        return [self._text_vectors[t] for t in texts]

    @property
    def available(self) -> bool:
        """Whether images can be analysed (the ``clip`` extra or a test encoder is there)."""
        return self._encoder_factory is not default_encoder_factory or clip_installed()

    def submit_analysis(self) -> Job:
        """Queue analysing the catalog images without a current embedding.

        A queued analysis is reused; while one runs, another one is queued (it covers
        images imported meanwhile and only encodes what the running one left).
        """
        queued = (j for j in self.jobs.list() if j.kind == CLIP_ANALYSIS)
        if (job := next((j for j in queued if j.status == JobStatus.QUEUED), None)) is not None:
            return job
        progress, token = ScanProgress(), CancelToken()
        return self.jobs.submit(
            CLIP_ANALYSIS,
            {},
            lambda: self._analyse(progress, token),
            progress=progress,
            cancel_token=token,
        )

    def pending_analysis(self) -> Job | None:
        """Return a queued or running analysis."""
        jobs = self.jobs.list()
        return next((j for j in jobs if j.kind == CLIP_ANALYSIS and j.status in ACTIVE), None)

    def resumers(self) -> dict[str, Resumer]:
        """Rerun an interrupted analysis after a restart (stored embeddings are kept)."""

        def resume(job: Job) -> Work:
            progress, token = ScanProgress(), CancelToken()
            job.progress, job.cancel_token = progress, token
            return lambda: self._analyse(progress, token)

        return {CLIP_ANALYSIS: resume}

    def submit_phrases(self) -> Job:
        """Queue encoding the prompt phrases without a vector (a queued job is reused)."""
        queued = (j for j in self.phrase_jobs.list() if j.status == JobStatus.QUEUED)
        if (job := next(queued, None)) is not None:
            return job
        progress, token = ScanProgress(), CancelToken()
        return self.phrase_jobs.submit(
            PHRASE_ANALYSIS,
            {},
            lambda: self._encode_phrases(progress, token),
            progress=progress,
            cancel_token=token,
        )

    def phrase_resumers(self) -> dict[str, Resumer]:
        """Go on with an interrupted phrase job after a restart (stored vectors are kept)."""

        def resume(job: Job) -> Work:
            progress, token = ScanProgress(), CancelToken()
            job.progress, job.cancel_token = progress, token
            return lambda: self._encode_phrases(progress, token)

        return {PHRASE_ANALYSIS: resume}

    async def _let_analyses_go_first(self, progress: ScanProgress, token: CancelToken) -> None:
        """Wait while an analysis or a duplicate scan is queued or running."""
        while any(j.status in ACTIVE for j in self.jobs.list()):
            token.check()
            progress.phase = "paused"
            await asyncio.sleep(PAUSE_POLL)

    async def _encode_phrases(self, progress: ScanProgress, token: CancelToken) -> PhraseResult:
        """Background work of a phrase job: the phrases, then the variant texts they decide."""

        async def pause() -> None:
            await self._let_analyses_go_first(progress, token)

        await pause()
        async with self.session_factory() as session:
            await encode_phrases(
                session,
                self.encoder,
                self.settings.model,
                progress=progress,
                cancel=token,
                checkpoint=session.commit,
                pause=pause,
            )
            await session.commit()
            phrases = replace(progress)  # the variant texts count anew
            await pause()
            variants = await encode_variant_texts(
                session,
                self.encoder,
                self.settings.model,
                progress=progress,
                cancel=token,
                checkpoint=session.commit,
                pause=pause,
            )
            await session.commit()
        progress.phase = "done"
        return PhraseResult(phrases.total, phrases.reused, phrases.encoded, variants)

    async def _analyse(self, progress: ScanProgress, token: CancelToken) -> AnalysisResultOut:
        """Background work of an analysis job: encode and store, then queue the phrases."""
        source = thumbnail_source(self.thumbnails) if self.thumbnails is not None else None
        async with self.session_factory() as session:
            await encode_outdated(
                session,
                self.encoder,
                await catalog_files(session),
                self.settings.model,
                progress=progress,
                cancel=token,
                checkpoint=session.commit,
                source=source,
                batch_size=self.settings.batch_size,
            )
            await session.commit()
            progress.phase = "prompts"
            await encode_prompts(
                session,
                self.encoder,
                self.settings.model,
                cancel=token,
                checkpoint=session.commit,
            )
            await session.commit()
            has_prompts = await session.scalar(select(exists(select(PromptImage.prompt_id))))
        if has_prompts:
            self.submit_phrases()
        progress.phase = "done"
        return AnalysisResultOut(
            images=progress.total,
            reused=progress.reused,
            encoded=progress.encoded,
            unreadable=progress.unreadable,
        )
