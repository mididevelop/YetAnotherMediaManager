"""A prompt cut into the pieces its coverage is judged by (``specs/prompt-abdeckung.md``).

No database: :func:`coverage_pieces` cuts a prompt text into short pieces, each with its
place in the text, so the lightbox can colour the prompt as it is written.

* Variant groups ``{a|b|…}`` (Midjourney permutations, Dynamic Prompts) give one piece per
  alternative, marked with the number of their group.
* LoRA tags, weights and brackets are left out; commas, semicolons, line breaks, the end
  of a sentence, ``::``, ``BREAK`` and Midjourney parameters (``--ar 2:3``) separate.
* Parts of more than :data:`MAX_WORDS` words are cut before words that usually start a
  new motif (``with``, ``wearing``, ``against``, …): single words say nothing to SigLIP
  (``making``, ``every``), short phrases do.
* Camera, lens and quality words (``Hasselblad``, ``85mm f/1.2``, ``masterpiece``) are
  marked *technical*: no picture shows them, they are not judged.
"""

import re
from dataclasses import dataclass
from enum import StrEnum

#: a part with more words is cut before a word of :data:`_CUT_BEFORE`
MAX_WORDS = 6
#: pieces are kept to this many characters (the stored phrase key)
MAX_CHARS = 200

_VARIANTS = re.compile(r"\{([^{}]*\|[^{}]*)\}")
_LORA = re.compile(r"<\s*(?:lora|lyco|hypernet)\s*:[^>]*>", re.IGNORECASE)
_MJ_PARAM = re.compile(r"(?<!\S)--[a-z]+(?:\s+[^\s,-][^\s,]*)?", re.IGNORECASE)
_WEIGHT = re.compile(r":\s*-?\d+(?:\.\d+)?\s*(?=[)\]>}]|$)")
_NOISE = re.compile(r"[()\[\]{}<>\\\"]")
_SEPARATOR = re.compile(r"::|[,;\n|]|\bBREAK\b|\.(?=\s|$)")
_WORDS = re.compile(r"\S+")
_LETTERS = re.compile(r"[^\W\d_]{3,}")
#: words that alone make no piece
_STOP = frozenset(
    "and are but for from has her his its not off one out she the them they this"
    " too two was who with".split()
)
_CUT_BEFORE = frozenset(
    "with while wearing holding against beside behind under over in on at from"
    " and near between to".split()
)
_TECHNICAL = re.compile(
    r"\b(?:canon|nikon|sony|hasselblad|fujifilm|leica|pentax|olympus|lumix|arri|"
    r"\d+\s?mm|f/\d|iso\s?\d|\d+k|uhd|hdr|raw photo|ultra hd|lens|shot on|"
    r"masterpiece|best quality|high quality|highest quality|top quality|"
    r"(?:highly|ultra|hyper)[ -]?detailed|intricate details?|"
    r"(?:hyper|ultra|photo)[ -]?realistic|hyperrealism|award[ -]winning|"
    r"trending on|artstation|octane|unreal engine|midjourney|"
    r"stable diffusion|sdxl|flux|absurdres|highres)\b",
    re.IGNORECASE,
)


class PieceKind(StrEnum):
    """What a piece of a prompt is."""

    PHRASE = "phrase"
    #: one alternative of a variant group
    VARIANT = "variant"
    #: camera, lens or quality words: not judged
    TECHNICAL = "technical"


@dataclass(frozen=True, slots=True)
class Piece:
    """A piece of a prompt and its place in the text."""

    #: lower case, cleaned: what is encoded (shared by every prompt using it)
    phrase: str
    #: characters ``start:end`` of the prompt text
    start: int
    end: int
    kind: PieceKind
    #: number of the variant group (from 0, in the order of the text); variants only
    group: int | None = None


def _blank(match: re.Match[str], fill: str = " ") -> str:
    """Return ``fill`` as long as the match (keeps every place in the text)."""
    return fill * len(match.group(0))


def _phrase(text: str) -> str:
    """Return the phrase to encode for a piece of text (lower case, cleaned)."""
    text = _WEIGHT.sub("", _NOISE.sub(" ", text))
    return " ".join(text.lower().split()).strip(" .:-_'")[:MAX_CHARS]


def _meaningful(phrase: str) -> bool:
    """Tell whether a phrase has a word of three letters or more that is not a stop word."""
    return any(w not in _STOP for w in _LETTERS.findall(phrase))


def _kind(phrase: str, default: PieceKind) -> PieceKind:
    return PieceKind.TECHNICAL if _TECHNICAL.search(phrase) else default


def _cut(words: list[re.Match[str]]) -> list[list[re.Match[str]]]:
    """Cut a long run of words before motif words, into pieces of two words or more."""
    if len(words) <= MAX_WORDS:
        return [words]
    pieces: list[list[re.Match[str]]] = [[]]
    for word in words:
        bare = word.group(0).lower().strip("()[]")
        if bare in _CUT_BEFORE and len(pieces[-1]) >= 2:
            pieces.append([])
        pieces[-1].append(word)
    # a piece still too long is cut in even parts
    even: list[list[re.Match[str]]] = []
    for piece in pieces:
        parts = -(-len(piece) // MAX_WORDS)
        size = -(-len(piece) // parts)
        even.extend(piece[i : i + size] for i in range(0, len(piece), size))
    return even


def coverage_pieces(text: str) -> list[Piece]:
    """Return the pieces of a prompt in the order of the text (see the module)."""
    pieces: list[Piece] = []
    work = text
    for group, match in enumerate(_VARIANTS.finditer(text)):
        offset = match.start(1)
        for alternative in re.finditer(r"[^|]+", match.group(1)):
            phrase = _phrase(alternative.group(0))
            if not _meaningful(phrase) and not _TECHNICAL.search(phrase):
                continue
            inner = alternative.group(0)
            start = offset + alternative.start() + len(inner) - len(inner.lstrip())
            end = offset + alternative.end() - (len(inner) - len(inner.rstrip()))
            pieces.append(Piece(phrase, start, end, _kind(phrase, PieceKind.VARIANT), group))
    # every edit keeps the length, so places in ``work`` are places in ``text``
    work = _VARIANTS.sub(lambda m: _blank(m, ","), work)
    work = _LORA.sub(lambda m: _blank(m, ","), work)
    work = _MJ_PARAM.sub(lambda m: _blank(m, ","), work)
    work = _WEIGHT.sub(_blank, work)
    work = _NOISE.sub(_blank, work)
    begin = 0
    for separator in [*_SEPARATOR.finditer(work), None]:
        stop = separator.start() if separator is not None else len(work)
        words = list(_WORDS.finditer(work, begin, stop))
        begin = separator.end() if separator is not None else stop
        for run in _cut(words) if words else []:
            start, end = run[0].start(), run[-1].end()
            phrase = _phrase(work[start:end])
            if not _meaningful(phrase) and not _TECHNICAL.search(phrase):
                continue
            pieces.append(Piece(phrase, start, end, _kind(phrase, PieceKind.PHRASE)))
    pieces.sort(key=lambda p: p.start)
    return pieces


def coverage_text(core: str, effective: str) -> str:
    """Return the text a prompt's coverage is judged on: its main part, else all of it."""
    return core if core.strip() else effective


def judged_phrases(text: str) -> set[str]:
    """Return the phrases of a prompt that are encoded (all but technical ones)."""
    return {p.phrase for p in coverage_pieces(text) if p.kind != PieceKind.TECHNICAL}
