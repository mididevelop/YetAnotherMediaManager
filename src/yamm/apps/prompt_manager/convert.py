"""Convert a prompt for another image generator (SDXL, Midjourney, Flux).

Mechanical parts are plain code (``specs/prompt-konvertierung.md``, section 3): Midjourney
parameters of the original (``--ar``, ``--no``, ``--seed``), variant groups ``{a|b}`` and
wildcards kept as they are, Automatic1111 weights and LoRA tags, the aspect ratio and
``--no`` of a Midjourney target, what a target cannot express. Only the wording
(keywords <-> sentences) is rewritten by a language model behind :class:`Rewriter`; its
answer is cleaned, and the result is a proposal the user reads before using it.

A prompt that is keywords already needs no model for SDXL: it is only tidied, with its
weights, LoRA tags and variant groups (:func:`needs_model`).
"""

import math
import re
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

#: counts the CLIP tokens of a text (without start and end token)
type TokenCounter = Callable[[str], int]

#: converted texts are cut here (generators ignore much more anyway)
MAX_LENGTH = 2000
#: Midjourney ``--no`` keeps this many words of the negative prompt at most
MAX_NO_WORDS = 12
#: a size within this ratio deviation snaps to a common aspect ratio
RATIO_TOLERANCE = 0.04
#: a prompt is keywords when this share of its parts has at most :data:`KEYWORD_WORDS` words
KEYWORD_SHARE = 0.7
KEYWORD_WORDS = 6
#: within this distance of :data:`KEYWORD_SHARE` the generator's model name decides
STYLE_MARGIN = 0.1
#: Automatic1111's factor of a pair of round brackets (square ones divide by it)
BRACKET_FACTOR = 1.1
#: tokens CLIP reads in one chunk (77 with start and end token)
CLIP_CHUNK = 75
#: SDXL's trained sizes (landscape; portrait is the same turned round)
SDXL_SIZES = ((1024, 1024), (1152, 896), (1216, 832), (1344, 768), (1536, 640))
#: generator values proposed when the original's do not fit SDXL
SDXL_CFG = 6.0
SDXL_STEPS = 30
SDXL_SAMPLER = "DPM++ 2M Karras"
#: an original with keywords and at least this CFG counts as made for SDXL (or SD)
MIN_SDXL_CFG = 4.0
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
    """The prompt is empty or the model returned nothing usable."""


class Target(StrEnum):
    """Generators a prompt can be written for."""

    SDXL = "sdxl"
    MIDJOURNEY = "midjourney"
    FLUX = "flux"


class Style(StrEnum):
    """How a prompt is written."""

    KEYWORDS = "keywords"
    SENTENCES = "sentences"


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
    #: the generator's model name (decides the style of borderline prompts)
    model: str | None = None


@dataclass(frozen=True, slots=True)
class Conversion:
    """A prompt written for ``target``."""

    target: Target
    text: str
    negative: str | None
    #: what could not be taken over or needs a look (German, shown with the proposal)
    notes: str | None
    #: whether the language model wrote the text (``False``: only tidied mechanically)
    rewritten: bool = True
    #: how the original is written (decides whether SDXL needs the model)
    style: Style | None = None
    #: SDXL: CLIP tokens of the text (variant groups by their longest alternative)
    tokens: int | None = None
    #: SDXL: size and generator values proposed for the text
    generator: GeneratorValues | None = None


@dataclass(frozen=True, slots=True)
class GeneratorValues:
    """Size and generator values proposed with an SDXL prompt."""

    width: int | None
    height: int | None
    cfg: float
    steps: int
    sampler: str


@dataclass(frozen=True, slots=True)
class MidjourneyParameters:
    """Midjourney parameters found in an original prompt."""

    #: ``--ar``/``--aspect`` as width and height
    ratio: tuple[int, int] | None = None
    #: the items of ``--no``
    no: tuple[str, ...] = ()
    seed: int | None = None
    #: the other parameters, as written (``--stylize``)
    dropped: tuple[str, ...] = ()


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
_MARKER_HINT = (
    " The prompt contains markers like ⟦1⟧; each stands for a choice of words. Keep every "
    "marker unchanged where it belongs."
)

_NETWORK_TAG = re.compile(r"<(?:lora|lyco|hypernet|embedding):[^>]*>", re.IGNORECASE)
_WEIGHT = re.compile(r"\(([^()]*?):[-+]?\d*\.?\d+\)")
_BRACKETS = re.compile(r"(?<!\\)[()\[\]{}]")
_ESCAPED = re.compile(r"\\([()\[\]{}])")
_BREAK = re.compile(r"\bBREAK\b")
_LEADING_LABEL = re.compile(r"^\W*(?:rewritten\s+)?prompt\s*:\s*", re.IGNORECASE)
_MJ_PARAMETER = re.compile(r"\s--\w+(?:\s+[^\s-][^\s]*)*")
#: a Midjourney parameter of an original with its value, up to the next one
_MJ_SOURCE_PARAMETER = re.compile(
    r"(?:^|(?<=\s))--([a-z]+)\b(.*?)(?=\s--[a-z]|\Z)", re.IGNORECASE | re.DOTALL
)
_RATIO = re.compile(r"(\d+)\s*:\s*(\d+)")
#: Dynamic Prompts' variant groups and wildcards: kept word for word
_GROUP = re.compile(r"\{[^{}]*\|[^{}]*\}|__[\w/*.-]+?__")
_VARIANTS = re.compile(r"\{([^{}]*\|[^{}]*)\}")
_WILDCARD = re.compile(r"__([\w/*.-]+?)__")
#: Dynamic Prompts' count (``2$$``, ``1-2$$``) and an alternative's weight (``0.5::``)
_PICK = re.compile(r"^\s*\d*(?:-\d*)?\$\$(?:[^$|]*\$\$)?")
_ALTERNATIVE_WEIGHT = re.compile(r"^\s*\d+(?:\.\d+)?\s*::")
_WORD = re.compile(r"\w+")
_PUNCTUATION = re.compile(r"[^\w\s]")
_MARKER = re.compile(r"⟦\s*(\d+)\s*⟧")
#: separators of a prompt's parts when its style is judged
_PARTS = re.compile(r"[,;\n]|\bBREAK\b")
_SENTENCE_END = re.compile(r"[.!?]\s+(?=[A-ZÄÖÜ])")
_SENTENCE_MODELS = re.compile(r"flux|midjourney|dall|imagen|gpt", re.IGNORECASE)
_KEYWORD_MODELS = re.compile(
    r"sdxl|sd[ _-]?[12]|pony|illustrious|noob|stable[ _-]?diffusion", re.IGNORECASE
)
#: tokens of Automatic1111's attention syntax (``parse_prompt_attention``)
_ATTENTION = re.compile(
    r"\\[()\[\]\\]|\(|\[|:\s*([+-]?(?:\d+\.?\d*|\.\d+))\s*\)|\)|\]|[^\\()\[\]:]+|:|\\"
)
_OPENING = "([{<"
_CLOSING = ")]}>"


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


def split_midjourney(text: str) -> tuple[str, MidjourneyParameters]:
    """Take the Midjourney parameters off an original prompt.

    Each parameter runs to the next one (Midjourney puts them at the end). ``--ar`` and
    ``--seed`` with an unreadable value count as dropped.
    """
    ratio: tuple[int, int] | None = None
    no: list[str] = []
    seed: int | None = None
    dropped: list[str] = []
    for match in _MJ_SOURCE_PARAMETER.finditer(text):
        name, value = match[1].lower(), match[2].strip(" ,\n\t")
        first = value.split()[0] if value.split() else ""
        if name in ("ar", "aspect") and (found := _RATIO.fullmatch(first)):
            width, height = int(found[1]), int(found[2])
            if width and height:
                ratio = (width, height)
                continue
        elif name == "no":
            no += [item.strip() for item in value.split(",") if item.strip()]
            continue
        elif name == "seed" and first.isdigit():
            seed = int(first)
            continue
        dropped.append(f"--{name}")
    rest = _MJ_SOURCE_PARAMETER.sub("", text)
    rest = re.sub(r"[\s,]+$", "", rest).strip()
    return rest, MidjourneyParameters(
        ratio, tuple(dict.fromkeys(no)), seed, tuple(dict.fromkeys(dropped))
    )


def protect(text: str) -> tuple[str, list[str]]:
    """Replace variant groups and wildcards by markers ``⟦1⟧``, ``⟦2⟧``, …."""
    groups: list[str] = []

    def mark(match: re.Match[str]) -> str:
        groups.append(match[0])
        return f"⟦{len(groups)}⟧"

    return _GROUP.sub(mark, text), groups


def restore(text: str, groups: list[str]) -> tuple[str, list[int]]:
    """Put the groups back in place of their markers; append those the text lost.

    Returns the text and the numbers of the appended groups. A marker that is repeated
    or unknown is removed.
    """
    placed: set[int] = set()

    def put(match: re.Match[str]) -> str:
        number = int(match[1])
        if not 1 <= number <= len(groups) or number in placed:
            return ""
        placed.add(number)
        return groups[number - 1]

    text = re.sub(r"\s+,", ",", _MARKER.sub(put, text))
    missing = [n for n in range(1, len(groups) + 1) if n not in placed]
    parts = [text.strip(" ,;"), *(groups[n - 1] for n in missing)]
    text = ", ".join(part for part in parts if part.strip())
    text = re.sub(r"\s*,(?:\s*,)+", ",", text)
    return " ".join(text.split()).strip(" ,"), missing


def split_parts(text: str) -> list[str]:
    """Split a prompt at commas and line breaks outside brackets and groups."""
    parts: list[str] = []
    current: list[str] = []
    depth = 0
    escaped = False
    for char in text:
        if escaped:
            current.append(char)
            escaped = False
            continue
        if char == "\\":
            escaped = True
        elif char in _OPENING:
            depth += 1
        elif char in _CLOSING:
            depth = max(0, depth - 1)
        elif char in ",\n" and depth == 0:
            parts.append("".join(current))
            current = []
            continue
        current.append(char)
    parts.append("".join(current))
    return [" ".join(part.split()) for part in parts if part.strip()]


def prompt_style(text: str, model: str | None = None) -> Style:
    """Tell keywords from sentences (``specs/prompt-konvertierung.md`` 3.3).

    Keywords: at least :data:`KEYWORD_SHARE` of the parts have at most
    :data:`KEYWORD_WORDS` words and no sentence ends before a capital letter. Near the
    share, a model name of a sentence generator (Flux, Midjourney, …) or of a keyword one
    (SDXL, Pony, …) decides.
    """
    protected = protect(split_midjourney(text)[0])[0]
    parts = [p for p in (strip_syntax(raw) for raw in _PARTS.split(protected)) if p]
    if not parts:
        return Style.KEYWORDS
    if _SENTENCE_END.search(strip_syntax(protected)):
        return Style.SENTENCES
    share = sum(len(part.split()) <= KEYWORD_WORDS for part in parts) / len(parts)
    if model and abs(share - KEYWORD_SHARE) < STYLE_MARGIN:
        if _SENTENCE_MODELS.search(model):
            return Style.SENTENCES
        if _KEYWORD_MODELS.search(model):
            return Style.KEYWORDS
    return Style.KEYWORDS if share >= KEYWORD_SHARE else Style.SENTENCES


def tidy_keywords(text: str) -> str:
    """Tidy a keyword prompt: spaces and empty items; a repeated part keeps its first place.

    Weights, LoRA tags, ``BREAK`` and groups stay as written.
    """
    kept: list[str] = []
    keys: set[str] = set()
    for part in split_parts(text):
        key = (strip_syntax(part) or part).lower()
        if key in keys:
            continue
        keys.add(key)
        kept.append(part)
    return ", ".join(kept)


def weighted_phrases(text: str) -> list[tuple[str, float]]:
    """Return the phrases of a prompt with a weight other than 1, in their order.

    Reads weights like Automatic1111: ``(a:1.3)``, ``((a))`` = 1.21, ``[a]`` = 0.91,
    nested ones multiplied. A phrase is a comma-separated piece of equally weighted text;
    pieces with ``:``, ``|`` or a marker (prompt editing, alternation, groups) are left out.
    """
    text = _BREAK.sub(",", _NETWORK_TAG.sub(",", text))
    runs: list[list[str | float]] = []
    round_open: list[int] = []
    square_open: list[int] = []

    def multiply(start: int, factor: float) -> None:
        for run in runs[start:]:
            run[1] = float(run[1]) * factor

    for match in _ATTENTION.finditer(text):
        token, weight = match[0], match[1]
        if token.startswith("\\") and len(token) > 1:
            runs.append([token[1:], 1.0])
        elif token == "(":
            round_open.append(len(runs))
        elif token == "[":
            square_open.append(len(runs))
        elif weight is not None and round_open:
            multiply(round_open.pop(), float(weight))
        elif token == ")" and round_open:
            multiply(round_open.pop(), BRACKET_FACTOR)
        elif token == "]" and square_open:
            multiply(square_open.pop(), 1 / BRACKET_FACTOR)
        else:
            runs.append([token, 1.0])
    for start in round_open:
        multiply(start, BRACKET_FACTOR)
    for start in square_open:
        multiply(start, 1 / BRACKET_FACTOR)

    merged: list[tuple[str, float]] = []
    for text_run, weight_run in runs:
        value = round(float(weight_run), 2)
        if merged and merged[-1][1] == value:
            merged[-1] = (merged[-1][0] + str(text_run), value)
        else:
            merged.append((str(text_run), value))
    found: dict[str, float] = {}
    for piece_text, value in merged:
        if value == 1.0:
            continue
        for piece in piece_text.split(","):
            phrase = " ".join(piece.split())
            if phrase and not any(c in phrase for c in ":|⟦") and phrase.lower() not in found:
                found[phrase.lower()] = value
    return list(found.items())


def _weight(value: float) -> str:
    return f"{value:.2f}".rstrip("0").rstrip(".")


def apply_weights(text: str, weights: list[tuple[str, float]]) -> str:
    """Give each weighted phrase its weight where it stands in ``text`` (first place only)."""
    for phrase, value in sorted(weights, key=lambda item: -len(item[0])):
        pattern = re.compile(rf"(?<![\w(]){re.escape(phrase)}(?![\w:])", re.IGNORECASE)
        for match in pattern.finditer(text):
            before = text[: match.start()]
            if before.count("(") > before.count(")"):  # inside a weight given already
                continue
            text = f"{before}({match[0]}:{_weight(value)}){text[match.end() :]}"
            break
    return text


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


def _negative(negative: str | None, no: tuple[str, ...]) -> str:
    """Join the negative prompt and the ``--no`` items of the original (no repeats)."""
    parts = split_parts(negative or "")
    keys = {(strip_syntax(part) or part).lower() for part in parts}
    parts += [item for item in no if item.lower() not in keys]
    return ", ".join(parts)


def needs_model(source: SourcePrompt, target: Target) -> bool:
    """Whether converting ``source`` for ``target`` needs the language model."""
    text = split_midjourney(source.text)[0]
    return target is not Target.SDXL or prompt_style(text, source.model) is Style.SENTENCES


def estimate_tokens(text: str) -> int:
    """Estimate CLIP tokens without the tokenizer: 1.1 per word, one per punctuation mark."""
    return math.ceil(1.1 * len(_WORD.findall(text))) + len(_PUNCTUATION.findall(text))


def countable(text: str) -> str:
    """Return the text CLIP reads of a prompt: groups by their longest alternative, no syntax."""

    def longest(match: re.Match[str]) -> str:
        body = _PICK.sub("", match[1])
        alternatives = [_ALTERNATIVE_WEIGHT.sub("", a).strip() for a in body.split("|")]
        return max(alternatives, key=len)

    text = _VARIANTS.sub(longest, text)
    text = _WILDCARD.sub(lambda match: match[1].replace("_", " ").replace("/", " "), text)
    return strip_syntax(text)


def fit_length(text: str, count: TokenCounter) -> tuple[str, int, str | None]:
    """Count the CLIP tokens of an SDXL prompt and break it after the first chunk.

    Up to :data:`CLIP_CHUNK` tokens nothing changes. Up to twice as many, ``BREAK`` goes
    after the last part that still fits into the first chunk, unless the prompt has its
    own. Longer prompts only get a note. Returns text, tokens and the note.
    """
    tokens = count(countable(text))
    if tokens <= CLIP_CHUNK:
        return text, tokens, None
    if tokens > 2 * CLIP_CHUNK:
        return text, tokens, f"{tokens} Token: über {2 * CLIP_CHUNK} wirkt der Rest kaum"
    if _BREAK.search(text):
        return text, tokens, None
    parts = split_parts(text)
    total = 0
    fitting = 0
    for index, part in enumerate(parts):
        total += count(countable(part)) + (1 if index else 0)  # the comma
        if total > CLIP_CHUNK:
            break
        fitting = index + 1
    if not 0 < fitting < len(parts):
        return text, tokens, None
    broken = f"{', '.join(parts[:fitting])} BREAK {', '.join(parts[fitting:])}"
    return broken, tokens, f"{tokens} Token: BREAK nach dem ersten Abschnitt gesetzt"


def sdxl_size(width: int | None, height: int | None) -> tuple[int, int] | None:
    """Return the SDXL size closest to the aspect ratio of ``width`` × ``height``."""
    if not width or not height or width < 1 or height < 1:
        return None
    sizes = [*SDXL_SIZES, *((h, w) for w, h in SDXL_SIZES if w != h)]
    ratio = width / height
    return min(sizes, key=lambda size: abs(math.log(size[0] / size[1] / ratio)))


def _number(value: float) -> str:
    return f"{value:g}".replace(".", ",")


def sdxl_generator(
    source: SourcePrompt, style: Style, ratio: tuple[int, int] | None = None
) -> tuple[GeneratorValues, str | None]:
    """Propose size and generator values for SDXL; the note names values changed.

    An original in keywords with a CFG of at least :data:`MIN_SDXL_CFG` was made for
    SDXL (or SD): its values stay, missing ones are filled in. Otherwise the defaults
    replace them. The seed is never taken over (another model makes another image).
    """
    width, height = source.width, source.height
    if not (width and height) and ratio:
        width, height = ratio
    size = sdxl_size(width, height)
    made_for_sdxl = (
        style is Style.KEYWORDS
        and source.cfg_scale is not None
        and source.cfg_scale >= MIN_SDXL_CFG
    )
    if made_for_sdxl and source.cfg_scale is not None:
        values = GeneratorValues(
            size[0] if size else None,
            size[1] if size else None,
            source.cfg_scale,
            source.steps or SDXL_STEPS,
            source.sampler or SDXL_SAMPLER,
        )
        return values, None
    values = GeneratorValues(
        size[0] if size else None, size[1] if size else None, SDXL_CFG, SDXL_STEPS, SDXL_SAMPLER
    )
    changed = [
        f"{name} {old} → {new}"
        for name, old, new in (
            (
                "CFG",
                _number(source.cfg_scale) if source.cfg_scale is not None else None,
                _number(SDXL_CFG),
            ),
            ("Steps", str(source.steps) if source.steps else None, str(SDXL_STEPS)),
            ("Sampler", source.sampler, SDXL_SAMPLER),
        )
        if old is not None and old != new
    ]
    return values, f"Für SDXL: {', '.join(changed)}" if changed else None


def _notes(
    source: SourcePrompt,
    target: Target,
    parameters: MidjourneyParameters,
    negative: str,
    *,
    rewritten: bool,
    loras_kept: bool,
    appended: int,
) -> list[str]:
    """Say what the original had and ``target`` cannot take over, and what needs a look."""
    notes: list[str] = []
    if not rewritten:
        notes.append("Ohne Modell übernommen (schon Stichworte)")
    lost: list[str] = []
    if target is not Target.SDXL:
        lost += [
            name
            for name, value in (
                ("Sampler", source.sampler),
                ("Steps", source.steps),
                ("CFG", source.cfg_scale),
                ("Seed", source.seed if source.seed is not None else parameters.seed),
            )
            if value is not None
        ]
    if target is Target.FLUX and negative:
        lost.append("Negativ-Prompt")
    if target is Target.MIDJOURNEY and negative and _no_clause(negative) is None:
        lost.append("Negativ-Prompt")
    if target is not Target.SDXL and _NETWORK_TAG.search(source.text):
        lost.append("LoRA-Tags")
    lost += parameters.dropped
    if lost:
        notes.append(f"Entfällt: {', '.join(lost)}")
    if loras_kept:
        notes.append("LoRAs übernommen – passen sie zum Zielmodell?")
    if appended:
        notes.append("Variantengruppe angehängt" if appended == 1 else "Variantengruppen angehängt")
    return notes


def _joined(notes: list[str | None]) -> str | None:
    return ". ".join(note for note in notes if note) or None


def convert_prompt(
    source: SourcePrompt,
    target: Target,
    rewriter: Rewriter | None,
    count_tokens: TokenCounter = estimate_tokens,
) -> Conversion:
    """Write ``source`` for ``target``; raises :class:`ConversionError` on an empty answer.

    ``rewriter`` may be ``None`` where :func:`needs_model` says no model is needed;
    ``count_tokens`` counts the CLIP tokens of an SDXL prompt (default: an estimate).
    """
    text, parameters = split_midjourney(source.text)
    protected, groups = protect(text)
    if not strip_syntax(protected):
        raise ConversionError("the prompt is empty")
    negative = _negative(source.negative, parameters.no)
    style = prompt_style(text, source.model)
    loras = list(dict.fromkeys(_NETWORK_TAG.findall(text))) if target is Target.SDXL else []
    rewritten = target is not Target.SDXL or style is Style.SENTENCES

    if rewritten:
        if rewriter is None:
            raise ConversionError("converting this prompt needs the model")
        instruction = _INSTRUCTIONS[target] + (_MARKER_HINT if groups else "")
        answer = clean_answer(rewriter.rewrite(instruction, strip_syntax(protected)), target)
        if not strip_syntax(_MARKER.sub("", answer)):
            raise ConversionError("the model returned no text")
        if target is Target.SDXL:
            answer = apply_weights(answer, weighted_phrases(protected))
        answer, missing = restore(answer, groups)
        if loras:
            answer = f"{answer.rstrip(' ,;.')}, {' '.join(loras)}"
    else:
        answer, missing = tidy_keywords(text), []
    notes: list[str | None] = [
        *_notes(
            source,
            target,
            parameters,
            negative,
            rewritten=rewritten,
            loras_kept=bool(loras),
            appended=len(missing),
        )
    ]

    if target is Target.MIDJOURNEY:
        parts = [answer]
        width, height = (source.width, source.height)
        if not (width and height) and parameters.ratio:
            width, height = parameters.ratio
        if ratio := aspect_ratio(width, height):
            parts.append(f"--ar {ratio}")
        if negative and (no := _no_clause(negative)):
            parts.append(f"--no {no}")
        return Conversion(target, " ".join(parts), None, _joined(notes), style=style)
    if target is Target.FLUX:
        return Conversion(target, answer, None, _joined(notes), style=style)

    answer, tokens, length_note = fit_length(answer, count_tokens)
    generator, generator_note = sdxl_generator(source, style, parameters.ratio)
    return Conversion(
        target,
        answer,
        tidy_keywords(negative) or None,
        _joined([*notes, length_note, generator_note]),
        rewritten,
        style,
        tokens,
        generator,
    )
