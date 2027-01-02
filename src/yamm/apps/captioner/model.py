"""The vision-language model of the captioner and the parsing of its answers.

torch and transformers are imported only when a model is created, so the module can be
imported without the ``clip`` extra.
"""

import logging
import re
import resource
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Protocol

from yamm.apps.captioner.settings import CaptionSettings

if TYPE_CHECKING:
    from PIL.Image import Image

#: prompt texts handed to the model as a hint at most this long
MAX_HINT = 1000
#: titles longer than this are cut at a word boundary
MAX_TITLE = 120
#: drawing further candidates of a converted prompt (the first is the most likely answer)
TEMPERATURE = 0.7
TOP_P = 0.9
#: a model call is reported as slow when the kernel takes this share of its CPU time ...
SLOW_KERNEL_SHARE = 0.25
#: ... or when it keeps fewer than this share of torch's threads busy for this long
SLOW_CORE_SHARE = 0.5
SLOW_AFTER_SECONDS = 30.0

log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class CallTiming:
    """What one model call took: wall time and the process's CPU time in user and kernel."""

    kind: str
    seconds: float
    user: float
    system: float
    tokens: int
    threads: int

    @property
    def cores(self) -> float:
        """Cores kept busy on average (CPU time over wall time)."""
        return (self.user + self.system) / self.seconds if self.seconds > 0 else 0.0

    @property
    def kernel_share(self) -> float:
        """Share of the CPU time spent in the kernel."""
        busy = self.user + self.system
        return self.system / busy if busy > 0 else 0.0

    @property
    def slow(self) -> bool:
        """Whether the CPU barely got on (``specs/prompt-konvertierung.md`` 6.2a).

        Much kernel time or few busy cores for a long call: the threads wait for each
        other, typically when the WSL VM gets too little CPU time from Windows.
        """
        if self.seconds < SLOW_AFTER_SECONDS:
            return False
        return self.kernel_share >= SLOW_KERNEL_SHARE or self.cores < SLOW_CORE_SHARE * self.threads

    def message(self) -> str:
        """Return the line logged for the call."""
        rate = self.tokens / self.seconds if self.seconds > 0 else 0.0
        return (
            f"model call ({self.kind}): {self.seconds:.1f} s, {self.tokens} tokens "
            f"({rate:.2f}/s), {self.cores:.1f} of {self.threads} cores, "
            f"kernel {self.kernel_share:.0%}"
        )


@dataclass(frozen=True, slots=True)
class Caption:
    """What the model wrote about an image (``None``: missing in its answer)."""

    title: str | None
    description: str | None


class Captioner(Protocol):
    """Writes a caption for an image."""

    #: Hugging Face id of the model
    model_name: str

    def describe(self, image: Image, hint: str | None = None) -> Caption:
        """Return title and description of an RGB image (blocking).

        ``hint``: the prompt the image was generated with, if any.
        """
        ...

    def rewrite(
        self, instruction: str, text: str, image: Image | None = None, sample: bool = False
    ) -> str:
        """Return ``text`` rewritten as ``instruction`` says (blocking).

        ``image``: shown before the text; ``sample``: draw the answer instead of taking the
        most likely one (another candidate of the same text).
        """
        ...

    def ask(self, image: Image, question: str) -> str:
        """Return the model's answer to ``question`` about an RGB image (blocking)."""
        ...


_INSTRUCTIONS = {
    "de": (
        "Beschreibe dieses Bild auf Deutsch. Antworte genau in diesem Format:\n"
        "Titel: <kurzer Titel, höchstens 6 Wörter>\n"
        "Beschreibung: <ein bis zwei sachliche Sätze darüber, was zu sehen ist>"
    ),
    "en": (
        "Describe this image in English. Answer exactly in this format:\n"
        "Title: <short title, at most 6 words>\n"
        "Description: <one or two factual sentences about what is shown>"
    ),
}
_HINTS = {
    "de": "Das Bild wurde mit diesem Prompt erzeugt (nur ein Hinweis; beschreibe, was zu "
    "sehen ist): «{hint}»\n\n",
    "en": "The image was generated with this prompt (a hint only; describe what is "
    "shown): «{hint}»\n\n",
}
_LABEL = re.compile(
    r"^\W*(?P<label>titel|title|beschreibung|description)\W*:\s*(?P<text>.*)$",
    re.IGNORECASE,
)


def instruction(language: str, hint: str | None = None) -> str:
    """Return the request to the model in ``language``, with the prompt ``hint``."""
    text = _INSTRUCTIONS[language]
    if hint and (hint := " ".join(hint.split())):
        if len(hint) > MAX_HINT:
            hint = hint[:MAX_HINT].rsplit(" ", 1)[0] + " …"
        text = _HINTS[language].format(hint=hint) + text
    return text


def _clean(text: str) -> str | None:
    """Collapse whitespace, drop Markdown emphasis and surrounding quotes."""
    text = " ".join(text.replace("**", "").replace("__", "").split())
    text = text.strip("\"'„“”«»` ")
    return text or None


def parse_caption(answer: str) -> Caption:
    """Read ``Titel:``/``Beschreibung:`` (or ``Title:``/``Description:``) from an answer.

    The description runs to the end of the answer; without the labels the whole answer
    is the description.
    """
    title: list[str] = []
    description: list[str] = []
    current: list[str] | None = None
    for line in answer.splitlines():
        if match := _LABEL.match(line):
            label = match["label"].lower()
            current = title if label in ("titel", "title") else description
            current.append(match["text"])
        elif current is description:
            description.append(line)
    if current is None:
        return Caption(None, _clean(answer))
    found = _clean(" ".join(title))
    if found and len(found) > MAX_TITLE:
        found = found[:MAX_TITLE].rsplit(" ", 1)[0] + " …"
    return Caption(found.rstrip(".") if found else None, _clean(" ".join(description)))


def model_installed() -> bool:
    """Whether torch and transformers (the ``clip`` extra) are installed."""
    from yamm.apps.semantic_search.encoder import clip_installed

    return clip_installed()


class ChatCaptioner(ABC):
    """A captioner asking a chat model; where the model runs is up to :meth:`generate`."""

    model_name: str

    def __init__(self, settings: CaptionSettings) -> None:
        """Keep the settings (language, lengths of the answers)."""
        self.model_name = settings.model
        self._settings = settings

    @abstractmethod
    def generate(
        self,
        text: str,
        image: Image | None,
        max_tokens: int,
        sample: bool = False,
        kind: str = "describe",
    ) -> str:
        """Run one chat turn (the image, if any, before the text); return the answer.

        ``sample``: draw the answer instead of taking the most likely one; ``kind`` names
        the call in the log.
        """

    def describe(self, image: Image, hint: str | None = None) -> Caption:
        """Return title and description of an RGB image."""
        text = instruction(self._settings.language, hint)
        return parse_caption(self.generate(text, image, self._settings.max_tokens))

    def rewrite(
        self, instruction: str, text: str, image: Image | None = None, sample: bool = False
    ) -> str:
        """Answer ``instruction`` for ``text``, with the image first if given (conversion)."""
        request = f"{instruction}\n\n{text}"
        return self.generate(request, image, self._settings.rewrite_tokens, sample, "rewrite")

    def ask(self, image: Image, question: str) -> str:
        """Answer ``question`` about ``image`` (tag proposals)."""
        return self.generate(question, image, self._settings.max_tokens, kind="ask")


class VlmCaptioner(ChatCaptioner):
    """A chat model taking images (``image-text-to-text``) from Hugging Face, on the CPU."""

    def __init__(self, settings: CaptionSettings) -> None:
        """Load the weights (downloaded into ``settings.model_dir`` on first use; blocking)."""
        import torch
        from transformers import AutoModelForImageTextToText, AutoProcessor
        from transformers.utils import logging as hf_logging

        hf_logging.set_verbosity_error()
        hf_logging.disable_progress_bar()
        super().__init__(settings)
        self._torch = torch
        directory = settings.model_dir
        self._processor = AutoProcessor.from_pretrained(settings.model, cache_dir=directory)
        # the auto class picks the model class at runtime; its stubs know no ``generate``
        self._model: Any = AutoModelForImageTextToText.from_pretrained(
            settings.model, cache_dir=directory, dtype=getattr(torch, settings.dtype)
        ).eval()

    def generate(
        self,
        text: str,
        image: Image | None,
        max_tokens: int,
        sample: bool = False,
        kind: str = "describe",
    ) -> str:
        """Run one chat turn and return the model's answer.

        Logs what the call took (``kind`` names it); a slow one as a warning. The CPU
        time is the whole process's, so other work running meanwhile counts too.
        """
        content: list[dict[str, object]] = [{"type": "text", "text": text}]
        if image is not None:
            content.insert(0, {"type": "image", "image": image})
        started = time.perf_counter()
        before = resource.getrusage(resource.RUSAGE_SELF)
        with self._torch.inference_mode():
            inputs = self._processor.apply_chat_template(
                [{"role": "user", "content": content}],
                add_generation_prompt=True,
                tokenize=True,
                return_dict=True,
                return_tensors="pt",
            )
            drawing = {"do_sample": True, "temperature": TEMPERATURE, "top_p": TOP_P}
            output = self._model.generate(
                **inputs,
                max_new_tokens=max_tokens,
                **(drawing if sample else {"do_sample": False}),
            )
        prompt_length = inputs["input_ids"].shape[1]
        after = resource.getrusage(resource.RUSAGE_SELF)
        timing = CallTiming(
            kind=f"{kind}, drawn" if sample else kind,
            seconds=time.perf_counter() - started,
            user=after.ru_utime - before.ru_utime,
            system=after.ru_stime - before.ru_stime,
            tokens=int(output.shape[1] - prompt_length),
            threads=self._torch.get_num_threads(),
        )
        if timing.slow:
            log.warning(
                "%s: the CPU barely gets on (too little CPU time for the VM?)", timing.message()
            )
        else:
            log.info("%s", timing.message())
        return self._processor.batch_decode(output[:, prompt_length:], skip_special_tokens=True)[0]
