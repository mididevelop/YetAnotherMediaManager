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
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Protocol

from PIL.Image import Image

from yamm.apps.prompt_manager.coverage import is_stop_word, is_technical

#: counts the CLIP tokens of a text (without start and end token)
type TokenCounter = Callable[[str], int]
#: SigLIP similarity of each text to the image; ``None`` when it cannot be judged
type Ranker = Callable[[Sequence[str]], Sequence[float] | None]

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
#: the SDXL instruction asks for at most this many words (about one CLIP chunk)
SDXL_MAX_WORDS = 60
#: generator values proposed when the original's do not fit SDXL
SDXL_CFG = 6.0
SDXL_STEPS = 30
SDXL_SAMPLER = "DPM++ 2M Karras"
#: an original with keywords and at least this CFG counts as made for SDXL (or SD)
MIN_SDXL_CFG = 4.0
#: a candidate keeping less of the original's content words is left out (if another is not)
MIN_KEPT = 0.5
#: an SDXL answer longer than this many words counts as too long (the instruction asks 60)
SDXL_LONG_WORDS = 75
#: an SDXL item (between commas) longer than this many words counts as a sentence
SDXL_ITEM_WORDS = 8
#: a longer original is converted for SDXL in sections of about this many words
SDXL_SECTION_WORDS = 60
#: an original of at most this many words is short: the model tends to pad it
SDXL_SHORT_WORDS = 25
#: an answer keeping less of a short original gives way to the original's own wording
SDXL_SHORT_KEPT = 0.75
#: an answer keeping less than this is taken for a translation, not for invented
MIN_SAME_LANGUAGE = 0.25
#: each section may give at least this many words
SDXL_SECTION_MIN = 15
#: a run of at least this many words that comes again later is dropped there
MIN_REPEAT_WORDS = 6
#: a run repeated right after itself is dropped from this many words
MIN_STUTTER_WORDS = 3
#: the notes name at most this many missing words
MAX_MISSING_NAMED = 8
#: words of at least four letters that carry no content (beside the coverage's stop words)
_FILLER = frozenset(
    "about above also after against along around back been before behind being below"
    " beside between both does down each even every from have having here into just"
    " like main more most much near only onto other over same some such than that"
    " their them then there these they this those through very well were what when"
    " where which while whose will with within without your"
    # German
    " aber alle allem allen aller alles auch dabei dass dein deine diese diesem diesen"
    " dieser dieses doch durch eine einem einen einer eines etwas hier ihre ihrem ihren"
    " immer jede jedem jeden jeder jedes kein keine nach noch oder ohne sehr seine"
    " sich sind über unter viel vom wenn werden wird zwischen".split()
)
#: words an SDXL item does not need at its start
_ITEM_LEADS = frozenset(
    "a an the and or with while is are she he it they her his its their".split()
)
#: where a run-on item is split: these words are dropped there …
_ITEM_JOINTS = frozenset("and with while who which that".split())
#: … and these start the next item
_ITEM_STARTS = frozenset(
    "in on at under against near behind beside beneath above below over between through"
    " wearing holding standing sitting looking featuring surrounded illuminated lit".split()
)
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

    def rewrite(
        self, instruction: str, text: str, image: Image | None = None, sample: bool = False
    ) -> str:
        """Return ``text`` rewritten as ``instruction`` says (blocking).

        ``image``: the image made from the prompt, shown first; ``sample``: draw the answer
        instead of taking the most likely one.
        """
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
    #: rewritten: answers the model wrote (after dropping empty and repeated ones)
    candidates: int | None = None
    #: rewritten: share of the original's content words the text keeps (0–1)
    kept: float | None = None
    #: rewritten: content words of the original the text lost
    missing: tuple[str, ...] = ()
    #: words of passages the original repeated, dropped before converting
    repeated: int = 0
    #: rewritten: what is wrong with the text (German; empty when nothing is)
    flaws: tuple[str, ...] = ()
    #: rewritten: the first answers had flaws, the model was asked once more
    retried: bool = False
    #: SDXL, rewritten: prompts of the catalog shown to the model as style examples
    examples: int | None = None
    #: rewritten, with an image vector: SigLIP similarity of the text to the image
    similarity: float | None = None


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
        "Rewrite the following image prompt as a prompt for Stable Diffusion XL: a list of "
        "short keywords and phrases of one to four words each, every item separated by a "
        "comma, the subject first, then setting, style, lighting and details. At most "
        f"{SDXL_MAX_WORDS} words in total: leave out repetitions and filler words, keep "
        "every important detail and invent nothing. No full sentences, no weights or "
        "brackets, no explanations. Answer with the prompt only."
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
#: for one section of a long original
_SECTION_INSTRUCTION = (
    "The following text is one part of a longer image prompt. List what it asks to see as "
    "keywords for Stable Diffusion XL: short phrases of one to four words each, every item "
    "separated by a comma, in the order of the text, in the words of the text. At most "
    "{words} words in total: the most concrete, visible things first, no repetitions, "
    "invent nothing. No full sentences, no weights or brackets, no explanations. Answer "
    "with the keywords only."
)
_IMAGE_HINT = (
    " The image shows the result of the prompt. Keep what the prompt asks for; where the"
    " image shows a detail clearly, prefer its wording. Invent nothing that is neither in"
    " the prompt nor in the image."
)
_EXAMPLES_HINT = (
    "\n\nPrompts of this collection that show the wanted form (not the content: take "
    "nothing from them):\n"
)
_RETRY_HINTS = {
    "commas": " Separate every item with a comma.",
    "sentences": " Write short items of one to four words, no sentences.",
    "long": (
        f" Use at most {SDXL_MAX_WORDS} words: drop the least important details and every"
        " repetition."
    ),
    "kept": " Keep the subject and every concrete detail of the original.",
}
_RETRY_LEAD = "\n\nYour last answer to this was not right."
_MARKER_HINT = (
    " The prompt contains markers like ⟦1⟧; each stands for a choice of words. Keep every "
    "marker unchanged where it belongs."
)

_NETWORK_TAG = re.compile(r"<(?:lora|lyco|hypernet|embedding):[^>]*>", re.IGNORECASE)
_WEIGHT = re.compile(r"\(([^()]*?):[-+]?\d*\.?\d+\)")
_BRACKETS = re.compile(r"(?<!\\)[()\[\]{}]")
_ESCAPED = re.compile(r"\\([()\[\]{}])")
_BREAK = re.compile(r"\bBREAK\b")
_LEADING_LABEL = re.compile(r"^\W*(?:rewritten\s+)?(?:prompt|keywords)\s*:\s*", re.IGNORECASE)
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
_LETTERS = re.compile(r"[^\W\d_]+")
_TOKEN = re.compile(r"\S+")
_NOT_WORD = re.compile(r"[^\w:.]")
_CONTENT_WORD = re.compile(r"[^\W\d_]{4,}")
_PUNCTUATION = re.compile(r"[^\w\s]")
_MARKER = re.compile(r"⟦\s*(\d+)\s*⟧")
#: separators of a prompt's parts when its style is judged
_PARTS = re.compile(r"[,;\n]|\bBREAK\b")
#: what ends an item of an answer: a separator or the end of a sentence
_ITEMS = re.compile(r"[,;\n]|[.!?](?:\s|$)|\bBREAK\b")
#: the bullet or number of a list item
_BULLET = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+", re.MULTILINE)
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


def _word_key(word: str) -> str:
    """Compare words without case and punctuation, with their weight (``(Red:1.2),``).

    A repeat with another weight is emphasis, not a copy: it stays.
    """
    return _NOT_WORD.sub("", word.lower()).strip(".:")


def _balanced(text: str) -> bool:
    return all(text.count(o) == text.count(c) for o, c in zip(_OPENING, _CLOSING, strict=True))


def remove_repeats(text: str) -> tuple[str, int]:
    """Drop passages a prompt repeats, keep their first place; return text and words dropped.

    A run of at least :data:`MIN_REPEAT_WORDS` words that came before is dropped, and a run
    of at least :data:`MIN_STUTTER_WORDS` words right after itself without a separator
    (``a photo of a photo of``; not ``a red dress, a red dress hem``). Words are compared
    without case and punctuation but with their weights (a weighted repeat is emphasis);
    a run that would cut brackets, groups or LoRA tags stays.
    """
    tokens = [m for m in _TOKEN.finditer(text) if _word_key(m[0])]
    keys = [_word_key(m[0]) for m in tokens]
    count = len(keys)
    starts: dict[tuple[str, ...], list[int]] = {}
    dropped: list[tuple[int, int]] = []
    j = 0
    indexed = 0
    while j < count:
        while indexed + MIN_STUTTER_WORDS <= j:  # earlier runs only, never overlapping
            starts.setdefault(tuple(keys[indexed : indexed + MIN_STUTTER_WORDS]), []).append(
                indexed
            )
            indexed += 1
        best = 0
        for i in starts.get(tuple(keys[j : j + MIN_STUTTER_WORDS]), ()):
            length = 0
            while j + length < count and i + length < j and keys[i + length] == keys[j + length]:
                length += 1
            stutter = i + length == j and not tokens[j - 1][0].endswith((",", ".", ";", ":"))
            if (length >= MIN_REPEAT_WORDS or stutter) and length > best:
                span = text[tokens[j].start() : tokens[j + length - 1].end()]
                if _balanced(span):
                    best = length
        if best >= MIN_STUTTER_WORDS:
            dropped.append((tokens[j].start(), tokens[j + best - 1].end()))
            j += best
        else:
            j += 1
    if not dropped:
        return text, 0
    for start, end in reversed(dropped):
        text = text[:start] + text[end:]
    text = re.sub(r"\s+([,.;])", r"\1", text)
    text = re.sub(r"([,;.])(?:\s*[,;])+", r"\1", text)
    text = re.sub(r"[ \t]{2,}", " ", text).strip(" ,;\n")
    return text, sum(sum(1 for m in tokens if start <= m.start() < end) for start, end in dropped)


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
    text = remove_repeats(split_midjourney(source.text)[0])[0]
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
    """Join notes into sentences (no full stop after one ending with ``?`` or ``!``)."""
    text = ""
    for note in filter(None, notes):
        text += (" " if text[-1] in ".?!" else ". ") + note if text else note
    return text or None


def example_text(text: str, model: str | None, count_tokens: TokenCounter) -> str | None:
    """Return a prompt as a style example for SDXL, or ``None`` if it shows no good form.

    Only keywords of at most :data:`CLIP_CHUNK` tokens qualify; the example is shown
    without syntax, variant groups by their longest alternative.
    """
    plain = split_midjourney(text)[0]
    if prompt_style(plain, model) is not Style.KEYWORDS:
        return None
    shown = countable(plain)
    if not shown or count_tokens(shown) > CLIP_CHUNK:
        return None
    return shown


def content_words(text: str) -> list[str]:
    """Return the words of ``text`` that carry content, lower case, each once.

    Words of at least four letters, without stop and filler words and without camera,
    lens or quality words.
    """
    words = (word.lower() for word in _CONTENT_WORD.findall(text))
    found = (w for w in words if not is_stop_word(w) and w not in _FILLER and not is_technical(w))
    return list(dict.fromkeys(found))


def _stem(word: str) -> str:
    """Return a crude stem: plural ``s`` (not ``ss``) and a final ``e`` off."""
    word = word.lower()
    if word.endswith("s") and not word.endswith("ss"):
        word = word[:-1]
    return word.removesuffix("e")


def kept_words(words: Sequence[str], text: str) -> tuple[float, list[str]]:
    """Return the share of ``words`` found in ``text`` (by stem) and the missing ones."""
    present = {_stem(word) for word in _LETTERS.findall(text)}
    missing = [word for word in words if _stem(word) not in present]
    return (1 - len(missing) / len(words) if words else 1.0), missing


@dataclass(frozen=True, slots=True)
class Candidate:
    """An answer of the model, finished, with what it keeps of the original's content."""

    text: str
    #: variant groups the answer lost and that were appended
    appended: int
    #: share of the original's content words kept, and the ones missing
    kept: float
    missing: list[str]
    #: what is wrong with it: keys of :data:`_RETRY_HINTS` and their German description
    flaws: dict[str, str] = field(default_factory=dict[str, str])
    #: SDXL: items without any word of the original, left out of the text
    invented: list[str] = field(default_factory=list[str])
    #: SDXL: the original's own wording, tidied, instead of an answer of the model
    own_wording: bool = False


def least_kept(words: Sequence[str], target: Target) -> float:
    """Return the share of content words an answer has to keep.

    :data:`MIN_KEPT`, for SDXL less when the original has more content words than an
    answer may have at all.
    """
    if target is not Target.SDXL or len(words) <= SDXL_LONG_WORDS:
        return MIN_KEPT
    return MIN_KEPT * SDXL_LONG_WORDS / len(words)


def answer_flaws(
    answer: str, target: Target, kept: float, least: float = MIN_KEPT
) -> dict[str, str]:
    """Return what is wrong with a model answer (``specs/prompt-konvertierung.md`` 6.2).

    SDXL: no commas, items like sentences, far more words than asked; every target:
    less than ``least`` of the original's content words kept. Variant markers count as
    one word.
    """
    found: dict[str, str] = {}
    if target is Target.SDXL:
        plain = strip_syntax(_MARKER.sub(" x ", answer))
        words = len(_WORD.findall(plain))
        items = [len(_WORD.findall(part)) for part in _ITEMS.split(plain)]
        if len([n for n in items if n]) <= 1 and words > SDXL_ITEM_WORDS:
            found["commas"] = "keine Kommas"
        elif max(items, default=0) > SDXL_ITEM_WORDS:
            found["sentences"] = "ganze Sätze statt Stichwörtern"
        if words > SDXL_LONG_WORDS:
            found["long"] = f"{words} Wörter statt höchstens {SDXL_MAX_WORDS}"
    if kept < least:
        found["kept"] = f"nur {round(kept * 100)} % des Inhalts behalten"
    return found


def _split_item(item: str) -> list[str]:
    """Split an item of more than :data:`SDXL_ITEM_WORDS` words at its joints.

    The joint nearest to the middle comes first; without one, a variant marker starts the
    next item. An item with neither stays as it is.
    """
    words = item.split()
    if len(words) <= SDXL_ITEM_WORDS:
        return [item]
    joints = [
        i
        for i in range(1, len(words) - 1)
        if words[i].lower() in _ITEM_JOINTS or words[i].lower() in _ITEM_STARTS
    ] or [i for i in range(1, len(words)) if _MARKER.match(words[i])]
    if not joints:
        return [item]
    at = min(joints, key=lambda i: abs(i - len(words) / 2))
    rest = at + 1 if words[at].lower() in _ITEM_JOINTS else at
    return [*_split_item(" ".join(words[:at])), *_split_item(" ".join(words[rest:]))]


def keyword_items(answer: str, seen: list[set[str]] | None = None) -> list[str]:
    """Return the keywords of a model answer for SDXL, tidied mechanically.

    Weights and brackets are dropped (the model never saw any: they are invented),
    sentences and run-on items are split, labels and leading articles removed. An item
    whose words are all in one earlier item is a repetition and left out (``seen``: the
    word stems of each item of earlier sections, extended here). Variant markers stay.
    """
    answer = _LEADING_LABEL.sub("", re.sub(r"^\s*```\w*\s*|\s*```\s*$", "", answer))
    plain = strip_syntax(_BULLET.sub(", ", answer).replace("\n", ", "))
    items: list[str] = []
    seen = [] if seen is None else seen
    for part in _ITEMS.split(plain):
        for piece in _split_item(" ".join(part.split())):
            words = piece.strip(" .:-\"'").split()
            while words and words[0].lower() in _ITEM_LEADS:
                words.pop(0)
            item = " ".join(words)
            keys = {_stem(word) for word in _WORD.findall(item)}
            if not keys or (any(keys <= s for s in seen) and not _MARKER.search(item)):
                continue
            seen.append(keys)
            items.append(item)
    return items


def _related(word: str, other: str) -> bool:
    """Whether two stems belong together: equal, or one's beginning in the other.

    ``rain``/``rainy`` and ``armor``/``armored`` do, ``red``/``redwood`` does not.
    """
    if word == other:
        return True
    short, long = sorted((word, other), key=len)
    return len(short) >= 4 and long.startswith(short[: max(4, len(short) - 2)])


def invented_items(items: Sequence[str], original: str) -> list[str]:
    """Return the items sharing no word with ``original`` (stop words do not count).

    Items with a variant marker or of stop words only are never among them.
    """
    known = {_stem(word) for word in _WORD.findall(original) if not is_stop_word(word.lower())}
    found: list[str] = []
    for item in items:
        words = {_stem(word) for word in _WORD.findall(item) if not is_stop_word(word.lower())}
        if not words or _MARKER.search(item):
            continue
        if not any(_related(word, other) for word in words for other in known):
            found.append(item)
    return found


def _sections(text: str) -> list[str]:
    """Split a long original into sections of similar length.

    Between sentences; a sentence longer than a section also at its commas.
    """
    total = len(_WORD.findall(text))
    number = math.ceil(total / SDXL_SECTION_WORDS)
    if number <= 1:
        return [text]
    sentences: list[str] = []
    for sentence in re.split(r"(?<=[.!?;])\s+|\n+", text):
        if len(_WORD.findall(sentence)) > SDXL_SECTION_WORDS:
            sentences += [f"{part}," for part in split_parts(sentence)]
        elif sentence.strip():
            sentences.append(sentence)
    sections: list[list[str]] = [[]]
    words = 0
    for sentence in sentences:
        if sections[-1] and words >= total * len(sections) / number:
            sections.append([])
        sections[-1].append(sentence)
        words += len(_WORD.findall(sentence))
    return [" ".join(section) for section in sections]


def _shorten(sections: list[list[str]], limit: int, needed: Sequence[str]) -> list[str]:
    """Join the items of all sections, at most ``limit`` words.

    Every section gives its items in turn, so the end of a long original is not lost.
    Items with a variant marker or a phrase of ``needed`` (weighted ones) always stay.
    """

    def must(item: str) -> bool:
        return bool(_MARKER.search(item)) or any(n.lower() in item.lower() for n in needed)

    order = [(s, i) for s, items in enumerate(sections) for i in range(len(items))]
    order.sort(
        key=lambda at: (not must(sections[at[0]][at[1]]), at[1] / len(sections[at[0]]), at[0])
    )
    taken: set[tuple[int, int]] = set()
    words = 0
    for s, i in order:
        size = len(_WORD.findall(sections[s][i]))
        if words + size <= limit or must(sections[s][i]):
            taken.add((s, i))
            words += size
    return [
        item for s, items in enumerate(sections) for i, item in enumerate(items) if (s, i) in taken
    ]


def _candidates(
    rewriter: Rewriter,
    target: Target,
    protected: str,
    groups: list[str],
    loras: list[str],
    image: Image | None,
    count: int,
    examples: Sequence[str] = (),
    retry: Sequence[str] = (),
) -> list[Candidate]:
    """Let the model write ``count`` answers (the first the most likely one), finished.

    ``retry``: flaws of earlier answers; the instruction then asks to avoid them and
    every answer is drawn.
    """
    extra = (
        (_IMAGE_HINT if image is not None else "")
        + (_MARKER_HINT if groups else "")
        + (_EXAMPLES_HINT + "\n".join(f"- {e}" for e in examples) if examples else "")
        + (_RETRY_LEAD + "".join(_RETRY_HINTS[f] for f in retry) if retry else "")
    )
    instruction = _INSTRUCTIONS[target] + extra
    plain = strip_syntax(protected)
    words = content_words(_MARKER.sub(" ", plain))
    weights = weighted_phrases(protected) if target is Target.SDXL else []
    sections = _sections(protected) if target is Target.SDXL else [plain]
    share = max(SDXL_SECTION_MIN, SDXL_LONG_WORDS // len(sections))
    section_instruction = _SECTION_INSTRUCTION.format(words=share) + extra
    original = " ".join([plain, *map(strip_syntax, groups)])
    found: dict[str, Candidate] = {}
    for number in range(max(1, count)):
        invented: list[str] = []
        sample = number > 0 or bool(retry)
        if target is Target.SDXL:
            listed: list[list[str]] = []
            seen: list[set[str]] = []
            for section in sections:
                request = section_instruction if len(sections) > 1 else instruction
                written = rewriter.rewrite(
                    request, strip_syntax(section), image=image, sample=sample
                )
                listed.append(keyword_items(written, seen))
            everything = [item for section in listed for item in section]
            same_language = kept_words(words, " ".join(everything))[0] >= MIN_SAME_LANGUAGE
            if image is None and same_language:  # an image may add what it shows
                invented = invented_items(everything, original)
                listed = [[item for item in part if item not in invented] for part in listed]
            items = _shorten(listed, SDXL_LONG_WORDS, [phrase for phrase, _ in weights])
            answer = ", ".join(items)
        else:
            answer = clean_answer(
                rewriter.rewrite(instruction, plain, image=image, sample=sample), target
            )
        if not strip_syntax(_MARKER.sub("", answer)):
            continue
        written = answer
        answer, missing_groups = restore(apply_weights(answer, weights), groups)
        if loras:
            answer = f"{answer.rstrip(' ,;.')}, {' '.join(loras)}"
        if answer not in found:
            kept, missing = kept_words(words, strip_syntax(answer))
            flaws = answer_flaws(written, target, kept, least_kept(words, target))
            found[answer] = Candidate(answer, len(missing_groups), kept, missing, flaws, invented)
    return list(found.values())


def _own_wording(protected: str, groups: list[str], loras: list[str]) -> Candidate | None:
    """Return a short original as keywords in its own wording, or ``None`` if it has flaws."""
    plain = strip_syntax(protected)
    words = content_words(_MARKER.sub(" ", plain))
    written = ", ".join(keyword_items(protected))
    kept, missing = kept_words(words, written)
    if not written or answer_flaws(written, Target.SDXL, kept):
        return None
    text, missing_groups = restore(apply_weights(written, weighted_phrases(protected)), groups)
    if loras:
        text = f"{text}, {' '.join(loras)}"
    return Candidate(text, len(missing_groups), kept, missing, own_wording=True)


def choose(candidates: Sequence[Candidate], rank: Ranker | None) -> tuple[Candidate, float | None]:
    """Pick the candidate to propose and its similarity to the image (if judged).

    Candidates without flaws come first, then those keeping at least :data:`MIN_KEPT` of
    the content words; when none does, the one keeping most counts. Of these the one most
    similar to the image wins; without a judgement the one keeping most.
    """
    eligible = (
        [c for c in candidates if not c.flaws]
        or [c for c in candidates if c.kept >= MIN_KEPT]
        or [max(candidates, key=lambda c: c.kept)]
    )
    scores = rank([countable(c.text) for c in eligible]) if rank is not None else None
    if scores is None or len(scores) != len(eligible):
        return max(eligible, key=lambda c: c.kept), None
    best = max(range(len(eligible)), key=lambda i: scores[i])
    return eligible[best], float(scores[best])


def _missing_note(missing: Sequence[str]) -> str | None:
    if not missing:
        return None
    named = ", ".join(missing[:MAX_MISSING_NAMED])
    return f"Fehlt: {named}{', …' if len(missing) > MAX_MISSING_NAMED else ''}"


def _invented_note(chosen: Candidate) -> str | None:
    if chosen.own_wording:
        return "Kurze Vorlage: eigener Wortlaut statt der Antwort des Modells"
    if not chosen.invented:
        return None
    named = ", ".join(chosen.invented[:MAX_MISSING_NAMED])
    return (
        f"Erfundenes entfernt: {named}{', …' if len(chosen.invented) > MAX_MISSING_NAMED else ''}"
    )


def _flaw_note(chosen: Candidate | None, retried: bool) -> str | None:
    if chosen is None or not (chosen.flaws or retried):
        return None
    if not chosen.flaws:
        return "Neu gezogen: die erste Antwort hatte Mängel"
    flaws = ", ".join(chosen.flaws.values())
    return f"Mängel{' (auch neu gezogen)' if retried else ''}: {flaws}"


def convert_prompt(
    source: SourcePrompt,
    target: Target,
    rewriter: Rewriter | None,
    count_tokens: TokenCounter = estimate_tokens,
    *,
    image: Image | None = None,
    candidates: int = 1,
    rank: Ranker | None = None,
    examples: Sequence[str] = (),
) -> Conversion:
    """Write ``source`` for ``target``; raises :class:`ConversionError` on an empty answer.

    ``rewriter`` may be ``None`` where :func:`needs_model` says no model is needed;
    ``count_tokens`` counts the CLIP tokens of an SDXL prompt (default: an estimate).
    The model sees ``image`` (the image made from the prompt) and writes ``candidates``
    answers; ``rank`` judges them against the image (``specs/prompt-konvertierung.md`` 6).
    """
    text, parameters = split_midjourney(source.text)
    text, repeated = remove_repeats(text)
    protected, groups = protect(text)
    if not strip_syntax(protected):
        raise ConversionError("the prompt is empty")
    negative = _negative(source.negative, parameters.no)
    style = prompt_style(text, source.model)
    loras = list(dict.fromkeys(_NETWORK_TAG.findall(text))) if target is Target.SDXL else []
    rewritten = target is not Target.SDXL or style is Style.SENTENCES

    chosen: Candidate | None = None
    similarity: float | None = None
    written = 0
    retried = False
    shown: list[str] = []
    if rewritten:
        if rewriter is None:
            raise ConversionError("converting this prompt needs the model")
        shown = list(examples) if target is Target.SDXL else []
        found = _candidates(rewriter, target, protected, groups, loras, image, candidates, shown)
        if not found:
            raise ConversionError("the model returned no text")
        chosen, similarity = choose(found, rank)
        if chosen.flaws:
            retried = True
            again = _candidates(
                rewriter, target, protected, groups, loras, image, 1, shown, list(chosen.flaws)
            )
            found += [c for c in again if c.text not in {f.text for f in found}]
            chosen, similarity = choose(found, rank)
        written = len(found)
        if (
            target is Target.SDXL
            and len(_WORD.findall(strip_syntax(protected))) <= SDXL_SHORT_WORDS
            and (chosen.flaws or chosen.kept < SDXL_SHORT_KEPT)
            and max(c.kept for c in found) >= MIN_SAME_LANGUAGE
            and (own := _own_wording(protected, groups, loras)) is not None
        ):
            chosen, similarity = choose([own], rank)
            retried = False
        answer, appended = chosen.text, chosen.appended
    else:
        answer, appended = tidy_keywords(text), 0
    notes: list[str | None] = [
        *_notes(
            source,
            target,
            parameters,
            negative,
            rewritten=rewritten,
            loras_kept=bool(loras),
            appended=appended,
        ),
        _missing_note(chosen.missing) if chosen else None,
        _invented_note(chosen) if chosen else None,
        f"Wiederholung entfernt ({repeated} Wörter)" if repeated else None,
        _flaw_note(chosen, retried),
    ]
    judged = {
        "style": style,
        "candidates": written or None,
        "kept": round(chosen.kept, 2) if chosen else None,
        "missing": tuple(chosen.missing) if chosen else (),
        "similarity": round(similarity, 4) if similarity is not None else None,
        "examples": len(shown) if shown else None,
        "repeated": repeated,
        "flaws": tuple(chosen.flaws.values()) if chosen else (),
        "retried": retried,
    }

    if target is Target.MIDJOURNEY:
        parts = [answer]
        width, height = (source.width, source.height)
        if not (width and height) and parameters.ratio:
            width, height = parameters.ratio
        if ratio := aspect_ratio(width, height):
            parts.append(f"--ar {ratio}")
        if negative and (no := _no_clause(negative)):
            parts.append(f"--no {no}")
        return Conversion(target, " ".join(parts), None, _joined(notes), **judged)
    if target is Target.FLUX:
        return Conversion(target, answer, None, _joined(notes), **judged)

    answer, tokens, length_note = fit_length(answer, count_tokens)
    generator, generator_note = sdxl_generator(source, style, parameters.ratio)
    return Conversion(
        target,
        answer,
        tidy_keywords(negative) or None,
        _joined([*notes, length_note, generator_note]),
        rewritten,
        tokens=tokens,
        generator=generator,
        **judged,
    )
