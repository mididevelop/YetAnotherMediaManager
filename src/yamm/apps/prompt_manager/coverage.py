"""A prompt cut into the pieces its coverage is judged by (``specs/prompt-abdeckung.md``).

No database: :func:`coverage_pieces` cuts a prompt text into short pieces, each with its
place in the text, so the lightbox can colour the prompt as it is written.

* Variant groups ``{a|b|…}`` (Dynamic Prompts) give one piece per alternative, marked with
  the number of their group; weights of alternatives (``{0.5::a|b}``) are left out. A group
  drawing more than one alternative (``{2$$a|b|c}``, ``{1-2$$…}``) has no single choice:
  its alternatives are plain phrases.
* A1111 alternation ``[a|b]`` (a step each) and prompt editing ``[a:b:0.5]`` (``a`` turns
  into ``b``) mix both into the image: each is a plain phrase.
* Wildcards (``__hair_color__``) stand for a value from a file YAMM does not know: they
  are marked *wildcard* and not judged.
* LoRA tags, weights and brackets are left out; commas, semicolons, line breaks, the end
  of a sentence, ``::``, ``BREAK`` and Midjourney parameters (``--ar 2:3``) separate.
* Parts of more than :data:`MAX_WORDS` words are cut before words that usually start a
  new motif (``with``, ``wearing``, ``against``, …; German ``mit``, ``trägt``, ``vor``, …):
  single words say nothing to SigLIP (``making``, ``every``), short phrases do.
* Camera, lens and quality words (``Hasselblad``, ``85mm f/1.2``, ``masterpiece``,
  ``Meisterwerk``) are marked *technical*: no picture shows them, they are not judged.

:func:`realise` puts the alternatives an image shows in place of their groups: the text
the image was most likely made from, for the prompt fit.
"""

import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from enum import StrEnum

#: a part with more words is cut before a word of :data:`_CUT_BEFORE`
MAX_WORDS = 6
#: pieces are kept to this many characters (the stored phrase key)
MAX_CHARS = 200

_VARIANTS = re.compile(r"\{([^{}]*\|[^{}]*)\}")
#: Dynamic Prompts' count of alternatives drawn (``2$$``, ``1-2$$``), with an own joiner
_PICK = re.compile(r"\s*(\d*)(?:(-)(\d*))?\$\$(?:[^$|]*\$\$)?")
#: weight of one alternative (``0.5::red``)
_ALTERNATIVE_WEIGHT = re.compile(r"\s*\d+(?:\.\d+)?\s*::")
_ALTERNATIVE = re.compile(r"[^|]+")
_WILDCARD = re.compile(r"__[\w/*.-]+?__")
#: A1111 brackets: alternation ``[a|b]`` or prompt editing ``[from:to:when]``
_BRACKET = re.compile(r"\[([^\[\]]*)\]")
_EDITING = re.compile(r"([^:]*):([^:]*):\s*\d+(?:\.\d+)?\s*")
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
    " too two was who with"
    # German
    " auf aus bei dem den der des die das ein eine einem einen einer eines für ihr ihre"
    " ihrem ihren ist mit nicht sein seine seinem seinen sie sind und vom von zum zur".split()
)
_CUT_BEFORE = frozenset(
    "with while wearing holding against beside behind under over in on at from"
    " and near between to"
    # German (not ``an``: the English article)
    " mit während trägt hält gegen neben hinter unter über vor im auf am bei aus"
    " zwischen und nahe zum zur".split()
)
_TECHNICAL = re.compile(
    r"\b(?:canon|nikon|sony|hasselblad|fujifilm|leica|pentax|olympus|lumix|arri|"
    r"\d+\s?mm|f/\d|iso\s?\d|\d+k|uhd|hdr|raw photo|ultra hd|lens|shot on|"
    r"masterpiece|best quality|high quality|highest quality|top quality|"
    r"(?:highly|ultra|hyper)[ -]?detailed|intricate details?|"
    r"(?:hyper|ultra|photo)[ -]?realistic|hyperrealism|award[ -]winning|"
    r"trending on|artstation|octane|unreal engine|midjourney|"
    r"stable diffusion|sdxl|flux|absurdres|highres|"
    r"meisterwerk|(?:beste|hohe|höchste) qualität|(?:sehr |hoch|ultra)[ -]?detailliert|"
    r"fotorealistisch|objektiv|aufgenommen mit|preisgekrönt)\b",
    re.IGNORECASE,
)


class PieceKind(StrEnum):
    """What a piece of a prompt is."""

    PHRASE = "phrase"
    #: one alternative of a variant group
    VARIANT = "variant"
    #: camera, lens or quality words: not judged
    TECHNICAL = "technical"
    #: a wildcard (``__name__``): its value is not known, not judged
    WILDCARD = "wildcard"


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


def is_stop_word(word: str) -> bool:
    """Tell whether a lower-case word alone makes no piece (``and``, ``with``, ``mit``, …)."""
    return word in _STOP


def is_technical(text: str) -> bool:
    """Tell whether a text names camera, lens or quality (``85mm``, ``masterpiece``, …)."""
    return _TECHNICAL.search(text) is not None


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


def _single(match: re.Match[str]) -> bool:
    """Tell whether a variant group draws exactly one alternative (no ``2$$``, ``1-2$$``)."""
    pick = _PICK.match(match.group(1))
    if pick is None:
        return True
    low, dash, high = pick.groups()
    return low in {"", "1"} and (dash is None or high == "1")


def _trimmed(text: str, spans: Iterator[tuple[int, int]]) -> Iterator[tuple[int, int]]:
    """Yield the spans without the spaces at their ends, empty ones left out."""
    for start, end in spans:
        inner = text[start:end]
        start += len(inner) - len(inner.lstrip())
        end -= len(inner) - len(inner.rstrip())
        if start < end:
            yield start, end


def _alternatives(match: re.Match[str]) -> Iterator[tuple[int, int]]:
    """Yield ``start, end`` in the text of each alternative of a variant group, trimmed."""
    body = match.group(1)
    pick = _PICK.match(body)
    begin = match.start(1) + (pick.end() if pick is not None else 0)

    def spans() -> Iterator[tuple[int, int]]:
        for alternative in _ALTERNATIVE.finditer(match.string, begin, match.end(1)):
            start, end = alternative.span()
            if weight := _ALTERNATIVE_WEIGHT.match(match.string, start, end):
                start = weight.end()
            yield start, end

    return _trimmed(match.string, spans())


def _mixed(match: re.Match[str]) -> list[tuple[int, int]] | None:
    """Return the parts of an A1111 alternation or prompt editing; ``None``: neither."""
    begin, end = match.span(1)
    if "|" in match.group(1):
        found = _ALTERNATIVE.finditer(match.string, begin, end)
        return list(_trimmed(match.string, (m.span() for m in found)))
    editing = _EDITING.fullmatch(match.string, begin, end)
    if editing is None:
        return None
    return list(_trimmed(match.string, iter([editing.span(1), editing.span(2)])))


def _wildcards(text: str, start: int, end: int) -> list[Piece]:
    return [
        Piece(m.group(0).lower(), m.start(), m.end(), PieceKind.WILDCARD)
        for m in _WILDCARD.finditer(text, start, end)
    ]


def coverage_pieces(text: str) -> list[Piece]:
    """Return the pieces of a prompt in the order of the text (see the module)."""
    pieces: list[Piece] = []
    work = text

    def add(start: int, end: int, kind: PieceKind, group: int | None = None) -> None:
        if found := _wildcards(text, start, end):
            pieces.extend(found)
            return
        phrase = _phrase(text[start:end])
        if _meaningful(phrase) or _TECHNICAL.search(phrase):
            pieces.append(Piece(phrase, start, end, _kind(phrase, kind), group))

    for group, match in enumerate(_VARIANTS.finditer(text)):
        single = _single(match)
        for start, end in _alternatives(match):
            add(
                start,
                end,
                PieceKind.VARIANT if single else PieceKind.PHRASE,
                group if single else None,
            )
    # every edit keeps the length, so places in ``work`` are places in ``text``
    work = _VARIANTS.sub(lambda m: _blank(m, ","), work)

    def mixed(match: re.Match[str]) -> str:
        parts = _mixed(match)
        if parts is None:
            return match.group(0)
        for start, end in parts:
            add(start, end, PieceKind.PHRASE)
        return _blank(match, ",")

    work = _BRACKET.sub(mixed, work)
    pieces.extend(_wildcards(work, 0, len(work)))
    work = _WILDCARD.sub(lambda m: _blank(m, ","), work)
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


def judged(piece: Piece) -> bool:
    """Tell whether a piece is encoded and scored (not technical words, not wildcards)."""
    return piece.kind not in {PieceKind.TECHNICAL, PieceKind.WILDCARD}


def judged_phrases(text: str) -> set[str]:
    """Return the phrases of a prompt that are encoded (see :func:`judged`)."""
    return {p.phrase for p in coverage_pieces(text) if judged(p)}


def realise(text: str, shown: Mapping[int, Piece]) -> str:
    """Return ``text`` with each variant group replaced by the alternative an image shows.

    ``shown``: per group number the variant piece shown (from :func:`coverage_pieces` of
    the same text); a group without one is left out, groups drawing more than one
    alternative stay as written.
    """
    parts: list[str] = []
    at = 0
    for group, match in enumerate(_VARIANTS.finditer(text)):
        if not _single(match):
            continue
        parts.append(text[at : match.start()])
        if (piece := shown.get(group)) is not None:
            parts.append(text[piece.start : piece.end])
        at = match.end()
    parts.append(text[at:])
    return "".join(parts)
