"""Rules for one scheme of file names (``specs/umbenennen.md`` § 3), without database.

:func:`clean` turns an old file name stem into the new one (form, hashes, post ids, the
artist of the folder, filler words); :func:`number` gives the files of one folder their
final names, counting on with ``-001`` where several would be called the same.
"""

import re
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

#: reasons a name changed, as the preview shows them
FORM = "form"
HASH = "hash"
POST_ID = "post_id"
ARTIST = "artist"
FILLER = "filler"
COPY = "copy"
CUT = "cut"
TAGS = "tags"
FOLDER = "folder"
NUMBER = "number"
PART = "part"

FILLER_WORDS = frozenset(
    {
        "vp8",
        "vp9",
        "webm",
        "mp4",
        "final",
        "copy",
        "kopie",
        "small",
        "hd",
        "hq",
        "1080p",
        "sfm",
        "patreon",
        "so",
    }
)
EXTENSIONS = {"jpeg": "jpg", "mpeg": "mpg", "tiff": "tif"}
MAX_STEM = 80
MIN_WIDTH = 3

_WORD = re.compile(r"[a-z0-9]+")
#: md5/sha1 glued to the end of a word (``yagskie6f42…``): the word before it stays
_HASH = re.compile(r"(.*?)(?:[0-9a-f]{32}|[0-9a-f]{40})")
#: uniqid: 12–13 hex characters with a digit
_HEX = re.compile(r"(?=[0-9a-f]*\d)[0-9a-f]{12,13}")
#: a longer word of hex only, with a digit and a letter: a hash, also shortened (30–38)
_LONG_HEX = re.compile(r"(?=[0-9a-f]*\d)(?=[0-9a-f]*[a-f])[0-9a-f]{14,}")
#: the groups of a UUID (8-4-4-4-12 hex), also cut off after the third
_UUID_HEAD = re.compile(r"[0-9a-f]{8}")
_UUID_GROUP = re.compile(r"[0-9a-f]{4}")
_UUID_REST = re.compile(r"[0-9a-f]{1,12}")
#: a DeviantArt id right before its UUID (``dach9zl-e88b7411-…``)
_DEVIANT_ID = re.compile(r"d[0-9a-z]{6}")
#: a short hash (7–11 hex with a digit and a letter): the name, if nothing but numbers is left
_SHORT_HEX = re.compile(r"(?=[0-9a-f]*\d)(?=[0-9a-f]*[a-f])[0-9a-f]{7,11}")
#: a six-digit hex code at the end, after real words (``zoey_96a4a0``, ``…-HQ-1FC3DD``)
_END_HEX = re.compile(r"(?=[0-9a-f]*\d)(?=[0-9a-f]*[a-f])[0-9a-f]{6}")
_POST_ID = re.compile(r"\d{4,9}")
#: a small counter after a post id (``-55595-1``)
_AFTER_ID = re.compile(r"\d{1,2}")
#: four digits that are a year, not a post id (``gargoyles_2014``)
_YEAR = re.compile(r"19[5-9]\d|20[0-3]\d")
#: parts of a name written with spaces between them (``half-life`` is one word pair)
_TOKENS = re.compile(r"\s+")
#: a date at the start of a name of numbers (``2022_03_14``, ``20200327``), maybe with a time
_DATE = re.compile(
    r"(?:(?:19[5-9]\d|20[0-3]\d)_(?:0[1-9]|1[0-2])_(?:0[1-9]|[12]\d|3[01])"
    r"|(?:19[5-9]\d|20[0-3]\d)(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01]))(?:_\d+)*"
)
#: an artist name glued and at least this long may be misspelt by one letter
_FUZZY_ARTIST = 6
_COPY = re.compile(r"\s*\(\d+\)$")
_DIGITS = re.compile(r"\d+")
#: a stem in the scheme, perhaps with the counter YAMM gave it
SETTLED = re.compile(r"([a-z0-9]+(?:_[a-z0-9]+)*)(?:-(\d{3,}))?")
_NATURAL = re.compile(r"(\d+)")


def words(text: str) -> list[str]:
    """Return the words of ``text``: ASCII, lower case, split at everything else."""
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return _WORD.findall(ascii_text.lower())


def extension(suffix: str) -> str:
    """Return the file suffix (without the dot) in the scheme: lower case, ``jpeg`` → ``jpg``."""
    lower = suffix.lower()
    return EXTENSIONS.get(lower, lower)


@dataclass(frozen=True, slots=True)
class Cleaned:
    """A stem after the rules and why it changed; ``stem`` is empty if nothing is left."""

    stem: str
    reasons: frozenset[str] = frozenset()


def _one_apart(a: str, b: str) -> bool:
    """Whether ``a`` and ``b`` differ by at most one letter (added, left out or changed)."""
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) > len(b):
        a, b = b, a
    for index, (x, y) in enumerate(zip(a, b, strict=False)):
        if x != y:
            rest = index + 1
            return a[index if len(a) < len(b) else rest :] == b[rest:]
    return True


def _is_artist(word: str, glued: str) -> bool:
    """Whether ``word`` is the artist ``glued``, also misspelt by one letter (``kmspaint``)."""
    if word == glued:
        return True
    if len(glued) < _FUZZY_ARTIST or len(word) < _FUZZY_ARTIST or word.isdigit():
        return False
    return _one_apart(word, glued)


def _drop_sequence(found: list[str], sequence: Sequence[str]) -> tuple[list[str], bool]:
    """Remove every run of ``sequence`` (and its words glued together) from ``found``."""
    if not sequence:
        return found, False
    glued = "".join(sequence)
    out: list[str] = []
    dropped = False
    index = 0
    size = len(sequence)
    while index < len(found):
        if found[index : index + size] == list(sequence):
            index += size
            dropped = True
        elif _is_artist(found[index], glued):
            index += 1
            dropped = True
        else:
            out.append(found[index])
            index += 1
    return out, dropped


def clean(
    stem: str,
    *,
    artists: Iterable[Sequence[str]] = (),
    drop_post_ids: bool = True,
    drop_hashes: bool = True,
) -> Cleaned:
    """Apply the rules of § 3.1–3.3 and 3.6 to an old file name ``stem``.

    ``artists`` are the names of the folder's artist as word lists (each ``aka`` name).
    """
    reasons: set[str] = set()
    text = stem
    if _COPY.search(text):
        text = _COPY.sub("", text)
        reasons.add(COPY)
    found = _without_parts(text, reasons)
    if drop_hashes:
        found = _without_hashes(found, reasons)
    if drop_post_ids:
        found = _without_post_id(found, reasons)
    for artist in artists:
        found, dropped = _drop_sequence(found, artist)
        if dropped:
            reasons.add(ARTIST)
    # only at the end: "final" is filler in "doa_final", not in "final_fantasy"
    while found and found[-1] in FILLER_WORDS:
        found = found[:-1]
        reasons.add(FILLER)
    result = "_".join(found)
    if len(result) > MAX_STEM:
        result = cut(found)
        reasons.add(CUT)
    if "_".join(words(text)) != text:
        reasons.add(FORM)
    return Cleaned(result, frozenset(reasons))


def _uuid_length(found: Sequence[str], start: int, *, after_id: bool = False) -> int:
    """Return how many words from ``start`` form a UUID (0: none there).

    A UUID splits into 8-4-4-4-12 hex words; a cut-off one needs the first three, or the
    first two right after a DeviantArt id (``after_id``), and a letter a–f among them.
    """
    groups = 1 if after_id else 2
    if not (
        start + groups < len(found)
        and _UUID_HEAD.fullmatch(found[start])
        and all(_UUID_GROUP.fullmatch(w) for w in found[start + 1 : start + 1 + groups])
    ):
        return 0
    end = start + 1 + groups
    # the further groups (4 hex), the last one or a cut-off one (up to 12 hex)
    while end < len(found) and end - start < 5 and _UUID_GROUP.fullmatch(found[end]):
        end += 1
    if end < len(found) and end - start < 5 and _UUID_REST.fullmatch(found[end]):
        end += 1
    # digits only are dates and numbers (``20230101_2024``), no UUID
    if not any(c in "abcdef" for word in found[start:end] for c in word):
        return 0
    return end - start


def _hash_or_number(word: str) -> bool:
    return bool(_SHORT_HEX.fullmatch(word) or _END_HEX.fullmatch(word)) or word.isdigit()


def _without_hashes(found: list[str], reasons: set[str]) -> list[str]:
    """Drop hashes, UUIDs and hex values, and the numbers right after one (``…_0504``).

    A word of hex only is dropped as a whole, also a shortened hash (no start of it is
    left as a name); a hash glued to a word keeps that word. A UUID goes with the
    DeviantArt id before it. A name of nothing but short hashes and numbers is left
    empty; a six-digit hex code at the end of real words goes.
    """
    kept: list[str] = []
    after_hash = False
    index = 0
    while index < len(found):
        word = found[index]
        after_id = bool(kept) and _DEVIANT_ID.fullmatch(kept[-1]) is not None
        if length := _uuid_length(found, index, after_id=after_id):
            reasons.add(HASH)
            if kept and _DEVIANT_ID.fullmatch(kept[-1]):
                kept.pop()
            index += length
            after_hash = True
            continue
        index += 1
        if _LONG_HEX.fullmatch(word) or _HEX.fullmatch(word):
            reasons.add(HASH)
            after_hash = True
        elif match := _HASH.fullmatch(word):
            reasons.add(HASH)
            after_hash = True
            if match[1]:
                kept.append(match[1])
        elif after_hash and word.isdigit():
            reasons.add(HASH)  # the counter of the hashed file
        else:
            after_hash = False
            kept.append(word)
    if any(_SHORT_HEX.fullmatch(w) for w in kept) and all(_hash_or_number(w) for w in kept):
        reasons.add(HASH)
        return []
    if len(kept) >= 2 and _END_HEX.fullmatch(kept[-1]) and not all(map(_hash_or_number, kept)):
        reasons.add(HASH)
        kept = kept[:-1]
    return kept


def _without_parts(text: str, reasons: set[str]) -> list[str]:
    """Return the words of ``text`` without repeated parts of a series.

    Where spaces separate the parts, a part that repeats an earlier one or
    goes on from it (``bioshock bioshock_infinite``, ``batman batman_(series)``) is left
    out; a name with ``_`` only loses a word written twice in a row.
    """
    tokens = [t for t in _TOKENS.split(text) if t]
    kept: list[str] = []
    seen: list[str] = []
    for token in tokens:
        key = "_".join(words(token))
        if key and any(key.startswith(f"{s}_") or (key == s and "_" in s) for s in seen):
            reasons.add(PART)
            continue
        if key:
            seen.append(key)
        kept += words(token)
    if len(tokens) == 1:  # one part: words only
        single: list[str] = []
        for word in kept:
            if single and word == single[-1] and not word.isdigit():
                reasons.add(PART)
                continue
            single.append(word)
        kept = single
    return kept


def _without_post_id(found: list[str], reasons: set[str]) -> list[str]:
    """Drop a post id at the end (4–9 digits, not a year), also with a counter after it."""
    if len(found) >= 2 and _AFTER_ID.fullmatch(found[-1]) and _POST_ID.fullmatch(found[-2]):
        if not _YEAR.fullmatch(found[-2]):
            reasons.add(POST_ID)
            return found[:-2]
    if found and _POST_ID.fullmatch(found[-1]) and not _YEAR.fullmatch(found[-1]):
        reasons.add(POST_ID)
        return found[:-1]
    return found


def cut(found: Sequence[str]) -> str:
    """Join ``found`` up to :data:`MAX_STEM` characters, at a word boundary if possible."""
    result = ""
    for word in found:
        joined = f"{result}_{word}" if result else word
        if len(joined) > MAX_STEM:
            break
        result = joined
    return result or found[0][:MAX_STEM]


def numbers_only(stem: str) -> bool:
    """Tell whether a cleaned ``stem`` is numbers only and no date (§ 3.4).

    Pages and frames (``001``), ids (``1190283447``) and what is left of a name in
    another script (``詰め合わせ2016_肉蟲`` → ``2016``) name nothing; a date does.
    """
    found = stem.split("_") if stem else []
    return bool(found) and all(w.isdigit() for w in found) and not _DATE.fullmatch(stem)


def fallback(tag_words: Sequence[str], folder: str, video: bool) -> tuple[str, str]:
    """Return a stem left empty and why (§ 3.4): from tags, else the folder, else bild/video.

    A folder name of numbers only (``76679143_1-8``) names nothing either.
    """
    if tag_words:
        return cut(tag_words), TAGS
    found = words(folder)
    if found and _DIGITS.fullmatch(found[0]):
        found = found[1:]
    if found and not numbers_only("_".join(found)):
        return cut(found), FOLDER
    return ("video" if video else "bild"), FOLDER


def settled(
    stem: str,
    suffixes: Iterable[str],
    *,
    artists: Iterable[Sequence[str]] = (),
    drop_post_ids: bool = True,
    drop_hashes: bool = True,
) -> tuple[str, int | None] | None:
    """Return ``(base, counter)`` if ``stem`` is in the scheme already (§ 3.7), else ``None``.

    The suffixes of its files must be in the scheme too, and the rules must leave the base
    as it is.
    """
    match = SETTLED.fullmatch(stem)
    if match is None or any(s != extension(s) for s in suffixes):
        return None
    base = match[1]
    rules = clean(base, artists=artists, drop_post_ids=drop_post_ids, drop_hashes=drop_hashes)
    if rules.stem != base or numbers_only(base):
        return None
    return base, int(match[2]) if match[2] else None


def natural_key(name: str) -> tuple[tuple[int, int | str], ...]:
    """Sort key: numbers by value (``p2`` before ``p10``), the rest ignoring case."""
    return tuple(
        (0, int(part)) if part.isdigit() else (1, part.casefold())
        for part in _NATURAL.split(name)
        if part
    )


@dataclass(slots=True)
class Unit:
    """Files of one old stem in a folder that get one new stem (an image and its variants)."""

    #: the old stem; also the unit's key in problems
    old: str
    #: the stem the rules give (empty: decided by :func:`number` from ``settled``)
    stem: str
    #: ``(base, counter)`` when the old name is in the scheme already
    settled: tuple[str, int | None] | None = None
    #: a name given by hand: taken as it is
    fixed: str | None = None
    #: sort key among the units of the same name (old name, date, id)
    order: tuple[object, ...] = ()
    #: the final stem, set by :func:`number`
    final: str = ""
    numbered: bool = False


def _free(stem: str, blocked: set[str]) -> bool:
    return stem.casefold() not in blocked


def number(units: Sequence[Unit], blocked: Iterable[str]) -> list[str]:
    """Give each of ``units`` (one folder) its final stem (§ 3.5); return the problems.

    ``blocked`` are the stems of files and folders that stay (case is ignored). A name
    given by hand that is blocked or given twice is a problem; its unit keeps the name
    and the caller leaves it out.
    """
    taken = {b.casefold() for b in blocked}
    problems: list[str] = []
    for unit in units:
        if unit.fixed is not None:
            key = unit.fixed.casefold()
            if key in taken:
                problems.append(unit.old)
            taken.add(key)
            unit.final = unit.fixed
    groups: dict[str, list[Unit]] = {}
    for unit in units:
        if unit.fixed is None:
            base = unit.settled[0] if unit.settled else unit.stem
            groups.setdefault(base.casefold(), []).append(unit)
    for members in groups.values():
        base = members[0].settled[0] if members[0].settled else members[0].stem
        if len(members) == 1 and (
            (members[0].settled is not None and members[0].settled[1] is not None)
            or _free(base, taken)
        ):
            unit = members[0]
            # a counter of an earlier run stays as written, even if alone now
            unit.final = unit.old if unit.settled is not None and unit.settled[1] else base
            taken.add(unit.final.casefold())
            continue
        kept = [u for u in members if u.settled is not None and u.settled[1] is not None]
        new = sorted((u for u in members if u not in kept), key=lambda u: u.order)
        for unit in kept:
            unit.final = unit.old
            taken.add(unit.final.casefold())
        counter = max((u.settled[1] for u in kept if u.settled and u.settled[1]), default=0)
        width = max(MIN_WIDTH, len(str(counter + len(new))))
        for unit in new:
            counter += 1
            while not _free(f"{base}-{counter:0{width}d}", taken):
                counter += 1
            unit.final = f"{base}-{counter:0{width}d}"
            unit.numbered = True
            taken.add(unit.final.casefold())
    return problems


def sidecar_name(name: str, old_image: str, new_image: str, old_stem: str, new_stem: str) -> str:
    """Return a sidecar's new name: ``image.ext.xmp`` follows the image, ``stem.json`` the stem."""
    lower = name.casefold()
    if lower.startswith(old_image.casefold() + "."):
        return new_image + name[len(old_image) :]
    if lower.startswith(old_stem.casefold() + "."):
        return new_stem + name[len(old_stem) :]
    return name


def tag_words(tags: Mapping[str, Sequence[str]]) -> list[str]:
    """Words of the series, then the persons of an image (at most two each, alphabetical)."""
    found: list[str] = []
    for kind in ("series", "character"):
        for label in sorted(tags.get(kind, ()), key=str.casefold)[:2]:
            found += words(label)
    return found
