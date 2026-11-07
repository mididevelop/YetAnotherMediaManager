"""Convert a prompt for another image generator (SDXL, Midjourney, Flux).

Mechanical parts are plain code: removing Automatic1111 weights and LoRA tags, the
aspect ratio and ``--no`` of Midjourney, what a target cannot express. Only the wording
(keywords <-> sentences) is rewritten by a language model behind :class:`Rewriter`; its
answer is cleaned, and the result is a proposal the user reads before using it.
"""

import math
import re
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

#: converted texts are cut here (generators ignore much more anyway)
MAX_LENGTH = 2000
#: Midjourney ``--no`` keeps this many words of the negative prompt at most
MAX_NO_WORDS = 12
#: a size within this ratio deviation snaps to a common aspect ratio
RATIO_TOLERANCE = 0.04
_COMMON_RATIOS = (
    (1, 1),
    (5, 4),
    (4, 3),
    (3, 2),
    (16, 9),
    (2, 1),
    (21, 9),
    (4, 5),
    (3, 4),
    (2, 3),
    (9, 16),
    (1, 2),
    (9, 21),
)


class ConversionError(RuntimeError):
    """The model returned nothing usable."""


class Target(StrEnum):
    """Generators a prompt can be written for."""

    SDXL = "sdxl"
    MIDJOURNEY = "midjourney"
    FLUX = "flux"


class Rewriter(Protocol):
    """A language model rewriting a text according to an instruction."""

    #: Hugging Face id of the model
    model_name: str

    def rewrite(self, instruction: str, text: str) -> str:
        """Return ``text`` rewritten as ``instruction`` says (blocking)."""
        ...


@dataclass(frozen=True, slots=True)
class SourcePrompt:
    """The parts of a stored prompt a conversion needs."""

    text: str
    negative: str | None = None
    width: int | None = None
    height: int | None = None
    #: parameters of the original that no other generator takes over
    sampler: str | None = None
    steps: int | None = None
    cfg_scale: float | None = None
    seed: int | None = None


@dataclass(frozen=True, slots=True)
class Conversion:
    """A prompt written for ``target``."""

    target: Target
    text: str
    negative: str | None
    #: what could not be taken over (German, shown with the proposal)
    notes: str | None


_INSTRUCTIONS = {
    Target.SDXL: (
        "Rewrite the following image prompt as a prompt for Stable Diffusion XL: "
        "comma-separated keywords and short phrases, the subject first, then setting, "
        "style, lighting and details. No full sentences, no weights or brackets, no "
        "explanations. Keep every important detail and invent nothing. "
        "Answer with the prompt only."
    ),
    Target.MIDJOURNEY: (
        "Rewrite the following image prompt for Midjourney: one or two vivid, concrete "
        "phrases or sentences about subject, setting, style and lighting, without "
        "keyword lists, weights, quality spam or parameters like --ar. Keep every "
        "important detail and invent nothing. Answer with the prompt only."
    ),
    Target.FLUX: (
        "Rewrite the following image prompt for Flux: a natural-language description in "
        "two to four full sentences covering subject, setting, style and lighting. No "
        "keyword lists, weights or brackets, and no negative terms. Keep every "
        "important detail and invent nothing. Answer with the prompt only."
    ),
}

_NETWORK_TAG = re.compile(r"<(?:lora|lyco|hypernet|embedding):[^>]*>", re.IGNORECASE)
_WEIGHT = re.compile(r"\(([^()]*?):[-+]?\d*\.?\d+\)")
_BRACKETS = re.compile(r"(?<!\\)[()\[\]{}]")
_ESCAPED = re.compile(r"\\([()\[\]{}])")
_BREAK = re.compile(r"\bBREAK\b")
_LEADING_LABEL = re.compile(r"^\W*(?:rewritten\s+)?prompt\s*:\s*", re.IGNORECASE)
_MJ_PARAMETER = re.compile(r"\s--\w+(?:\s+[^\s-][^\s]*)*")


def strip_syntax(text: str) -> str:
    """Remove weights, brackets, LoRA tags and ``BREAK`` of Automatic1111-style prompts."""
    text = _NETWORK_TAG.sub(" ", text)
    while (reduced := _WEIGHT.sub(r"\1", text)) != text:  # nested weights, inside out
        text = reduced
    text = _BRACKETS.sub("", text)
    text = _ESCAPED.sub(r"\1", text)
    text = _BREAK.sub(" ", text)
    text = re.sub(r"\s*,(?:\s*,)+", ",", text)  # empty items left by removed tags
    text = re.sub(r"^[\s,]+|[\s,]+$", "", text)
    return " ".join(text.split())


def aspect_ratio(width: int | None, height: int | None) -> str | None:
    """Return ``W:H`` for an image size, snapped to a common ratio when close to one."""
    if not width or not height or width < 1 or height < 1:
        return None
    ratio = width / height
    for w, h in _COMMON_RATIOS:
        if abs(ratio / (w / h) - 1) <= RATIO_TOLERANCE:
            return f"{w}:{h}"
    divisor = math.gcd(width, height)
    return f"{width // divisor}:{height // divisor}"


def clean_answer(answer: str, target: Target) -> str:
    """Tidy a model answer: no fences, labels, quotes, line breaks or Midjourney parameters."""
    text = answer.strip()
    if text.startswith("```"):
        text = re.sub(r"^```\w*\s*|\s*```$", "", text)
    text = _LEADING_LABEL.sub("", " ".join(text.split()))
    text = text.strip("\"'„“”«»` ")
    if target is Target.MIDJOURNEY:
        text = _MJ_PARAMETER.sub("", " " + text).strip()
    if len(text) > MAX_LENGTH:
        text = text[:MAX_LENGTH].rsplit(" ", 1)[0]
    return text


def _no_clause(negative: str) -> str | None:
    """Return the Midjourney ``--no`` list for a negative prompt (first words only)."""
    words = [w.strip() for w in strip_syntax(negative).split(",") if w.strip()]
    return ", ".join(words[:MAX_NO_WORDS]) or None


def _dropped(source: SourcePrompt, target: Target) -> str | None:
    """Name what the original had and ``target`` cannot take over."""
    lost: list[str] = []
    if target is not Target.SDXL:
        lost += [
            name
            for name, value in (
                ("Sampler", source.sampler),
                ("Steps", source.steps),
                ("CFG", source.cfg_scale),
                ("Seed", source.seed),
            )
            if value is not None
        ]
    if target is Target.FLUX and source.negative:
        lost.append("Negativ-Prompt")
    if target is Target.MIDJOURNEY and source.negative and _no_clause(source.negative) is None:
        lost.append("Negativ-Prompt")
    if source.text and _NETWORK_TAG.search(source.text):
        lost.append("LoRA-Tags")
    return f"Entfällt: {', '.join(lost)}" if lost else None


def convert_prompt(source: SourcePrompt, target: Target, rewriter: Rewriter) -> Conversion:
    """Write ``source`` for ``target``; raises :class:`ConversionError` on an empty answer."""
    plain = strip_syntax(source.text)
    if not plain:
        raise ConversionError("the prompt is empty")
    answer = clean_answer(rewriter.rewrite(_INSTRUCTIONS[target], plain), target)
    if not answer:
        raise ConversionError("the model returned no text")
    negative = strip_syntax(source.negative) if source.negative else ""
    if target is Target.MIDJOURNEY:
        parts = [answer]
        if ratio := aspect_ratio(source.width, source.height):
            parts.append(f"--ar {ratio}")
        if negative and (no := _no_clause(negative)):
            parts.append(f"--no {no}")
        return Conversion(target, " ".join(parts), None, _dropped(source, target))
    return Conversion(
        target,
        answer,
        negative or None if target is Target.SDXL else None,
        _dropped(source, target),
    )
