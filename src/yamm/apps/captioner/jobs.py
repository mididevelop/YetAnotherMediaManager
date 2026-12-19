"""Captioning jobs: queue runs over catalog images, resume them after a restart.

The model is loaded when a run first needs it and released when the run ends (it takes
a few GB of memory, and runs are rare). The jobs have a queue of their own: a run takes
hours for thousands of images and must not hold up the analyses after an import.
"""

import asyncio
from collections.abc import Callable, Sequence
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from yamm.apps.captioner.conversion import (
    ConversionProgress,
    ConversionResult,
    convert_image,
)
from yamm.apps.captioner.model import Captioner, VlmCaptioner, model_installed
from yamm.apps.captioner.service import (
    CaptionOptions,
    CaptionProgress,
    CaptionResult,
    caption_images,
)
from yamm.apps.captioner.settings import CaptionSettings
from yamm.apps.captioner.tagging import TagProposalOptions, propose_tags
from yamm.apps.captioner.tokens import clip_token_counter
from yamm.apps.captioner.topics import TextsEncoder, suggest_topic_names
from yamm.apps.prompt_manager.convert import Target, TokenCounter, estimate_tokens
from yamm.shared.jobs import ACTIVE, CancelToken, Job, JobRunner, Resumer, Work

#: job kind of captioning catalog images
CAPTIONS = "captions"
#: job kind of proposing tags for catalog images
TAG_PROPOSALS = "tag_proposals"
#: job kind of suggesting names for the topics of the semantic search
TOPIC_NAMES = "topic_names"
#: job kind of converting the prompt of one image for other generators
PROMPT_CONVERSIONS = "prompt_conversions"
CAPTIONS_MISSING = "captioner dependencies missing, run: uv sync --extra clip"

type CaptionerFactory = Callable[[CaptionSettings], Captioner]


def default_captioner_factory(settings: CaptionSettings) -> Captioner:
    """Load the model of ``settings`` (requires ``uv sync --extra clip``)."""
    if not model_installed():
        raise RuntimeError(CAPTIONS_MISSING)
    return VlmCaptioner(settings)


class ImageCaptioner:
    """Long-lived state of the captioner: settings, model factory and job queue."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        jobs: JobRunner,
        settings: CaptionSettings,
        factory: CaptionerFactory = default_captioner_factory,
        encode_texts: TextsEncoder | None = None,
        clip_model: str | None = None,
    ) -> None:
        """Keep the collaborators (no I/O happens here).

        ``encode_texts``: the encoder of the search by content, ranks suggested topic names
        and the candidates of a prompt conversion; ``clip_model``: its model (whose image
        vectors the candidates are compared with).
        """
        self.session_factory = session_factory
        self.jobs = jobs
        self.settings = settings
        self._factory = factory
        self._encode_texts = encode_texts
        self._clip_model = clip_model

    @property
    def available(self) -> bool:
        """Whether images can be captioned (the ``clip`` extra or a test model is there)."""
        return self._factory is not default_captioner_factory or model_installed()

    def submit(self, image_ids: Sequence[int], options: CaptionOptions) -> Job:
        """Queue captioning ``image_ids`` (duplicates dropped, order kept)."""
        progress = CaptionProgress(image_ids=list(dict.fromkeys(image_ids)))
        token = CancelToken()
        params = {
            "images": progress.total,
            "fields": list(options.fields),
            "overwrite": options.overwrite,
            "use_prompt": options.use_prompt,
        }
        return self.jobs.submit(
            CAPTIONS,
            params,
            self._work(options, progress, token),
            progress=progress,
            cancel_token=token,
        )

    def submit_tag_proposals(self, image_ids: Sequence[int], overwrite: bool = True) -> Job:
        """Queue proposing tags for ``image_ids`` (duplicates dropped, order kept)."""
        progress = CaptionProgress(image_ids=list(dict.fromkeys(image_ids)))
        token = CancelToken()
        options = TagProposalOptions(overwrite, self.settings.language)
        params = {"images": progress.total, "overwrite": overwrite}
        return self.jobs.submit(
            TAG_PROPOSALS,
            params,
            self._tagging_work(options, progress, token),
            progress=progress,
            cancel_token=token,
        )

    def submit_topic_names(self, cluster_ids: Sequence[int]) -> Job:
        """Queue suggesting names for the topics ``cluster_ids`` (order kept)."""
        progress = CaptionProgress(image_ids=list(dict.fromkeys(cluster_ids)))
        token = CancelToken()
        return self.jobs.submit(
            TOPIC_NAMES,
            {"topics": progress.total},
            self._topic_work(progress, token),
            progress=progress,
            cancel_token=token,
        )

    def _topic_work(self, progress: CaptionProgress, token: CancelToken) -> Work:
        async def run() -> CaptionResult:
            if self._encode_texts is None:
                raise RuntimeError("the search by content is not set up")
            loaded: list[Captioner] = []

            async def load() -> Captioner:
                if not loaded:
                    loaded.append(await asyncio.to_thread(self._factory, self.settings))
                return loaded[0]

            return await suggest_topic_names(
                self.session_factory,
                load,
                self._encode_texts,
                self.settings.language,
                progress,
                token,
            )

        return run

    def submit_conversion(self, image_id: int, targets: Sequence[Target]) -> Job:
        """Queue converting the prompt of ``image_id`` for ``targets`` (order kept)."""
        wanted = list(dict.fromkeys(targets))
        progress = ConversionProgress(image_id=image_id, targets=[str(t) for t in wanted])
        token = CancelToken()
        params = {"image_id": image_id, "targets": progress.targets}
        return self.jobs.submit(
            PROMPT_CONVERSIONS,
            params,
            self._conversion_work(wanted, progress, token),
            progress=progress,
            cancel_token=token,
        )

    def _conversion_work(
        self, targets: Sequence[Target], progress: ConversionProgress, token: CancelToken
    ) -> Work:
        async def run() -> ConversionResult:
            loaded: list[Captioner] = []

            async def load() -> Captioner:
                if not loaded:
                    loaded.append(await asyncio.to_thread(self._factory, self.settings))
                return loaded[0]

            count_tokens: TokenCounter = estimate_tokens
            if Target.SDXL in targets and self._factory is default_captioner_factory:
                count_tokens = await asyncio.to_thread(clip_token_counter, self.settings.model_dir)
            return await convert_image(
                self.session_factory,
                load,
                targets,
                progress,
                token,
                count_tokens,
                image_size=self.settings.image_size if self.settings.convert_with_image else None,
                candidates=self.settings.convert_candidates,
                encode_texts=self._encode_texts,
                clip_model=self._clip_model,
                examples=self.settings.convert_examples,
            )

        return run

    def pending(self) -> Job | None:
        """Return a queued or running captioning job."""
        jobs = self.jobs.list()
        return next((j for j in jobs if j.kind == CAPTIONS and j.status in ACTIVE), None)

    def resumers(self) -> dict[str, Resumer]:
        """Continue an interrupted run after a restart where it stopped."""

        def resume(job: Job) -> Work | None:
            stored: dict[str, Any] = job.progress if isinstance(job.progress, dict) else {}
            if not stored.get("image_ids"):
                return None
            progress = CaptionProgress(
                image_ids=[int(i) for i in stored["image_ids"]],
                processed=int(stored.get("processed", 0)),
                written=int(stored.get("written", 0)),
                skipped=int(stored.get("skipped", 0)),
                failed=int(stored.get("failed", 0)),
            )
            options = CaptionOptions(
                fields=tuple(job.params.get("fields", ())) or CaptionOptions().fields,
                overwrite=bool(job.params.get("overwrite", False)),
                use_prompt=bool(job.params.get("use_prompt", True)),
            )
            token = CancelToken()
            job.progress, job.cancel_token = progress, token
            return self._work(options, progress, token)

        return {CAPTIONS: resume}

    def _tagging_work(
        self, options: TagProposalOptions, progress: CaptionProgress, token: CancelToken
    ) -> Work:
        async def run() -> CaptionResult:
            loaded: list[Captioner] = []

            async def load() -> Captioner:
                if not loaded:
                    loaded.append(await asyncio.to_thread(self._factory, self.settings))
                return loaded[0]

            return await propose_tags(
                self.session_factory, load, self.settings.image_size, options, progress, token
            )

        return run

    def _work(self, options: CaptionOptions, progress: CaptionProgress, token: CancelToken) -> Work:
        async def run() -> CaptionResult:
            # the model lives only as long as this run
            loaded: list[Captioner] = []

            async def load() -> Captioner:
                if not loaded:
                    loaded.append(await asyncio.to_thread(self._factory, self.settings))
                return loaded[0]

            return await caption_images(
                self.session_factory,
                load,
                self.settings.image_size,
                options,
                progress,
                token,
            )

        return run
