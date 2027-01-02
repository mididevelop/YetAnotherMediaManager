"""The captioner's model on the GPU of the upscale agent, with the CPU as fallback."""

import io
import logging
import time
from collections.abc import Callable
from typing import TYPE_CHECKING

from yamm.apps.captioner.model import TEMPERATURE, TOP_P, ChatCaptioner
from yamm.apps.captioner.settings import CaptionSettings
from yamm.apps.upscaler.remote import AgentClient
from yamm.apps.upscaler.runner import UpscaleError

if TYPE_CHECKING:
    from PIL.Image import Image

#: seconds the CPU is used after the agent could not answer, before it is asked again
RETRY_AFTER = 60.0

log = logging.getLogger(__name__)


def _png(image: Image) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    return buffer.getvalue()


class AgentCaptioner(ChatCaptioner):
    """Asks the agent; answers on the CPU while the agent cannot.

    The agent cannot when it is off or too old, its GPU is busy with a video, or it has
    another model than the one configured here. The CPU's model is loaded on first need.
    """

    def __init__(
        self,
        settings: CaptionSettings,
        agent: AgentClient,
        load_local: Callable[[CaptionSettings], ChatCaptioner],
        retry_after: float = RETRY_AFTER,
    ) -> None:
        """Keep the collaborators (neither the agent is asked nor a model loaded yet)."""
        super().__init__(settings)
        self._agent = agent
        self._load_local = load_local
        self._retry_after = retry_after
        self._local: ChatCaptioner | None = None
        self._checked = False
        self._ask_again_at = 0.0

    def generate(
        self,
        text: str,
        image: Image | None,
        max_tokens: int,
        sample: bool = False,
        kind: str = "describe",
    ) -> str:
        """Run one chat turn on the agent, or on the CPU if it cannot."""
        if time.monotonic() >= self._ask_again_at:
            try:
                return self._on_agent(text, image, max_tokens, sample, kind)
            except UpscaleError as exc:
                log.warning("image model on the CPU for now: %s", exc)
                self._checked = False
                self._ask_again_at = time.monotonic() + self._retry_after
        if self._local is None:
            self._local = self._load_local(self._settings)
        return self._local.generate(text, image, max_tokens, sample, kind)

    def _on_agent(
        self, text: str, image: Image | None, max_tokens: int, sample: bool, kind: str
    ) -> str:
        if not self._checked:
            self._check()
        started = time.perf_counter()
        answer, tokens = self._agent.chat(
            text,
            _png(image) if image is not None else None,
            max_tokens=max_tokens,
            temperature=TEMPERATURE if sample else 0.0,
            top_p=TOP_P if sample else 1.0,
        )
        log.info(
            "model call (%s): %.1f s, %d tokens on the agent",
            f"{kind}, drawn" if sample else kind,
            time.perf_counter() - started,
            tokens,
        )
        return answer

    def _check(self) -> None:
        """Raise :class:`UpscaleError` unless the agent has the configured model."""
        captions = self._agent.status().get("captions")
        if not captions:
            raise UpscaleError("the agent has no image model (<Captions> LlamaModel there)")
        if not captions.get("available"):
            raise UpscaleError(str(captions.get("reason")))
        if captions.get("model") != self._settings.model:
            raise UpscaleError(
                f"the agent has {captions.get('model')}, configured is {self._settings.model}"
            )
        self._checked = True
