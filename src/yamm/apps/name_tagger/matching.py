"""Find names in paths: pure rules, no database (``specs/namen.md``).

A path is read folder by folder plus the file name. Each part is cut into words at
everything that is no letter or digit, so ``lara_croft``, ``Lara-Croft`` and
``lara croft`` are the same. Only whole words count (a number or hash glued to the
last one is cut off: ``quinn6f42387d…``), and the longest name wins:
``rachel amber`` is not also ``rachel``, whether or not ``rachel amber`` is approved.

A name counts for an image when the image lies in the name's own folder, when the name
is set to count ``anywhere``, or, for a character, when its series is named in the path
too. Everything else is unsure and only counted.
"""

import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from enum import StrEnum
from functools import lru_cache
from pathlib import PurePosixPath
from typing import Literal

type Key = tuple[str, ...]


class NameKind(StrEnum):
    """What a name stands for."""

    ARTIST = "artist"
    SERIES = "series"
    CHARACTER = "character"
    OTHER = "other"


#: a level of folders named after a series or a character, whichever is known by that name
KNOWN: Literal["known"] = "known"
type Level = NameKind | Literal["known"] | None

#: parent tag of the artists
ARTIST_ROOT = "artist"


def is_artist_path(path: str) -> bool:
    """Whether ``path`` names a tag right below the top-level ``artist`` (``artist|Ann``)."""
    root, sep, name = path.partition("|")
    return bool(sep) and root.casefold() == ARTIST_ROOT and bool(name.strip()) and "|" not in name


#: single words up to this length count as too common to be matched anywhere
SHORT_WORD = 5
#: images a folder on the character level needs to be proposed as a character
MIN_CHARACTER_IMAGES = 10
MAX_CHARACTER_WORDS = 3
MAX_LABEL = 60
#: how alike a name and an existing tag must be to propose that tag
SIMILARITY = 0.88
#: endings artists add to or leave off their name
ARTIST_ENDINGS = ("sfm", "3d", "studio", "art")
#: folder names that only sort, whatever level they are on
GENERIC = frozenset(
    "animation animations anime archive archives art comic comics fanart gif gifs image images"
    " img misc miscellaneous mixed new old other others pics pictures poster posters random set"
    " sets sorted stories unknown unsorted various video videos vids".split()
)
_WORDS = re.compile(r"[^\W_]+")
_AKA = re.compile(r"\s+(?:aka|a\.k\.a\.)\s+", re.IGNORECASE)
_LONG_NUMBER = re.compile(r"\d{3}")
#: what may be glued to the last word of a name: a number or a hash (``quinn6f42387d…``)
_GLUED = re.compile(r"\d+|(?=.*\d)[0-9a-f]{8,}")
#: letters a word needs before something glued to it is cut off
_MIN_GLUED_TO = 3


@lru_cache(maxsize=100_000)
def key_of(text: str) -> Key:
    """Return the words of ``text``, case-folded."""
    return tuple(_WORDS.findall(text.casefold()))


@dataclass(frozen=True, slots=True)
class Rule:
    """What the folders below ``dir`` are named after, level by level (``None``: nothing).

    A level :data:`KNOWN` holds series and characters mixed (``artists/<artist>/tifa`` next
    to ``artists/<artist>/overwatch``): a folder there stands for the known name it is.
    """

    dir: str
    levels: tuple[Level, ...]

    def below(self, path: str) -> list[str] | None:
        """Return the folders of ``path`` below :attr:`dir` (``None``: not below it)."""
        if not path.startswith(f"{self.dir}/"):
            return None
        return path[len(self.dir) + 1 :].split("/")[:-1]


@dataclass(frozen=True, slots=True)
class Name:
    """A name to look for."""

    id: int
    kind: NameKind
    words: tuple[str, ...]
    series_id: int | None = None
    anywhere: bool = False
    approved: bool = False
    ignored: bool = False

    def rivals(self, other: Name) -> bool:
        """Return whether ``other``, written the same, makes it unclear which one is meant.

        An ignored name never does, a proposed one not to an approved one.
        """
        return other is not self and not other.ignored and (other.approved or not self.approved)

    @property
    def keys(self) -> frozenset[Key]:
        """Return the ways to write it, cut into words."""
        return frozenset(k for w in self.words if (k := key_of(w)))


@dataclass(frozen=True, slots=True)
class Match:
    """The names (ids) of one path."""

    #: named by the folder the image lies in
    folder: frozenset[int] = frozenset()
    #: named elsewhere in the path, and counting
    named: frozenset[int] = frozenset()
    #: occurring in the path, but not counting
    unsure: frozenset[int] = frozenset()

    @property
    def sure(self) -> frozenset[int]:
        """Return the names that count."""
        return self.folder | self.named


def folder_words(folder: str) -> list[str]:
    """Return the names a folder gives (``a aka b``: both)."""
    return [w.strip() for w in _AKA.split(folder) if w.strip()]


def rule_for(rules: Iterable[Rule], path: str) -> tuple[Rule, list[str]] | None:
    """Return the innermost rule for ``path`` and the folders below its folder."""
    found = [(r, below) for r in rules if (below := r.below(path)) is not None]
    return max(found, key=lambda f: len(f[0].dir), default=None)


class Matcher:
    """Looks up all names in paths."""

    def __init__(self, names: Iterable[Name], rules: Iterable[Rule]) -> None:
        """Index ``names`` by their words."""
        self.names = {n.id: n for n in names}
        self.rules = list(rules)
        self._by_key: dict[Key, list[Name]] = defaultdict(list)
        self._by_place: dict[tuple[NameKind, int | None, Key], int] = {}
        for name in self.names.values():
            for key in name.keys:
                self._by_key[key].append(name)
                self._by_place.setdefault((name.kind, name.series_id, key), name.id)
        self._longest: dict[str, int] = {}
        for key in self._by_key:
            self._longest[key[0]] = max(self._longest.get(key[0], 0), len(key))
        self._words = {word for key in self._by_key for word in key}
        #: characters by the first words of their names (``tifa`` → ``tifa lockhart``)
        self._by_start: dict[Key, list[Name]] = defaultdict(list)
        for name in self.names.values():
            if name.kind is NameKind.CHARACTER:
                for key in name.keys:
                    for end in range(1, len(key)):
                        self._by_start[key[:end]].append(name)
        self._folders: dict[str, frozenset[Key]] = {}

    def place(self, kind: NameKind, series_id: int | None, key: Key) -> int | None:
        """Return the name a folder of ``kind`` (below that series) stands for."""
        return self._by_place.get((kind, series_id, key))

    def _unglued(self, word: str) -> str:
        """Return the word of a name that ``word`` is with a number or hash behind it."""
        if word in self._words or not any(c.isdigit() for c in word):
            return word
        for end in range(len(word) - 1, _MIN_GLUED_TO - 1, -1):
            head = word[:end]
            if head in self._words and not head.isdigit() and _GLUED.fullmatch(word, end):
                return head
        return word

    def _keys(self, text: str) -> frozenset[Key]:
        """Return the names in ``text``: from left to right, the longest one each time."""
        words = tuple(map(self._unglued, key_of(text)))
        found = set()
        at = 0
        while at < len(words):
            for length in range(self._longest.get(words[at], 0), 0, -1):
                key = words[at : at + length]
                if len(key) == length and key in self._by_key:
                    found.add(key)
                    at += length
                    break
            else:
                at += 1
        return frozenset(found)

    def _folder_keys(self, folder: str) -> frozenset[Key]:
        keys = self._folders.get(folder)
        if keys is None:
            keys = self._folders[folder] = self._keys(folder)
        return keys

    def known(self, key: Key, series: int | None) -> Name | None:
        """Return the series or character called ``key`` (a character of ``series`` first).

        A character may be called by the start of its name (``tifa`` for ``tifa lockhart``)
        when no name is called ``key``. ``None`` when there is none or it is unclear which
        one is meant.
        """
        named = [
            n
            for n in self._by_key.get(key, ())
            if n.kind in (NameKind.SERIES, NameKind.CHARACTER) and not n.ignored
        ]
        candidates = named or list(
            {n.id: n for n in self._by_start.get(key, ()) if not n.ignored}.values()
        )
        if series is not None:
            own = [n for n in candidates if n.series_id == series]
            candidates = own or candidates
        clear = [n for n in candidates if not any(map(n.rivals, candidates))]
        return clear[0] if len(clear) == 1 else None

    def _own(self, rule: Rule, folders: Sequence[str]) -> set[int]:
        own: set[int] = set()
        series: int | None = None
        for kind, folder in zip(rule.levels, folders, strict=False):
            if kind is None:
                continue
            if kind == KNOWN:
                for word in folder_words(folder):
                    if (name := self.known(key_of(word), series)) is not None:
                        own.add(name.id)
                        series = name.id if name.kind is NameKind.SERIES else name.series_id
                continue
            parent = series if kind is NameKind.CHARACTER else None
            if kind is NameKind.CHARACTER and parent is None:
                continue
            for word in folder_words(folder):
                if (name_id := self.place(kind, parent, key_of(word))) is not None:
                    own.add(name_id)
                    if kind is NameKind.SERIES:
                        series = name_id
        return own

    def match(self, path: str) -> Match:
        """Return the names of ``path`` (an absolute file path)."""
        found = rule_for(self.rules, path)
        pure = PurePosixPath(path)
        folders = found[1] if found else list(pure.parts[1:-1])
        own = self._own(*found) if found else set()
        keys = set(self._keys(pure.stem))
        for folder in folders:
            keys |= self._folder_keys(folder)
        hits = {n.id for k in keys for n in self._by_key[k]} - own
        around = own | hits
        named, unsure = set(), set()
        for key in keys:
            candidates = self._by_key[key]
            for name in candidates:
                if name.id in own:
                    continue
                with_series = name.series_id is not None and name.series_id in around
                # the same word for two names: only its series tells which one is meant
                alone = name.anywhere and not any(map(name.rivals, candidates))
                (named if with_series or alone else unsure).add(name.id)
        return Match(frozenset(own), frozenset(named), frozenset(unsure - named))


# --- finding new names ---------------------------------------------------------------------


@dataclass(slots=True)
class Found:
    """A name found on a level of a rule that no known name covers yet."""

    kind: NameKind
    label: str
    spellings: list[str] = field(default_factory=list)
    #: the words of the series it was found below (characters)
    series: Key | None = None
    images: int = 0


def counts_anywhere(kind: NameKind, words: Iterable[str]) -> bool:
    """Return whether a new name should count outside its folder too."""
    if kind is NameKind.OTHER:
        return True
    for key in map(key_of, words):
        if len(key) == 1 and (kind is NameKind.CHARACTER or len(key[0]) <= SHORT_WORD):
            return False
    return True


def _nameable(folder: str, kind: NameKind) -> bool:
    key = key_of(folder)
    if not key or folder.startswith("_") or len(folder) > MAX_LABEL or "|" in folder:
        return False
    if all(w in GENERIC or w.isdigit() for w in key):
        return False
    return kind is not NameKind.CHARACTER or (
        len(key) <= MAX_CHARACTER_WORDS and not any(_LONG_NUMBER.search(w) for w in key)
    )


def discover(paths: Iterable[str], rules: Sequence[Rule]) -> list[Found]:
    """Return the names the folders of ``rules`` give, series before their characters.

    Levels of known names (:data:`KNOWN`) give none.

    Folders that only sort (``_vidz``, ``misc``, numbers) are left out; so are folders on
    the character level that hold few images or look like the title of a set.
    """
    folders: Counter[str] = Counter(p.rpartition("/")[0] for p in paths)
    found: dict[tuple[NameKind, Key | None, Key], Found] = {}
    for folder, images in folders.items():
        if (hit := rule_for(rules, f"{folder}/")) is None:
            continue
        series: Key | None = None
        for kind, name in zip(hit[0].levels, hit[1], strict=False):
            if kind is None or kind == KNOWN or not _nameable(name, kind):
                continue
            label, *spellings = folder_words(name)
            key = key_of(label)
            if kind is NameKind.CHARACTER and (series is None or key == series):
                continue
            parent = series if kind is NameKind.CHARACTER else None
            entry = found.setdefault(
                (kind, parent, key), Found(kind, label.strip(), spellings, parent)
            )
            entry.images += images
            if kind is NameKind.SERIES:
                series = key
    names = [
        f
        for f in found.values()
        if f.kind is not NameKind.CHARACTER or f.images >= MIN_CHARACTER_IMAGES
    ]
    order = list(NameKind)
    return sorted(names, key=lambda f: (order.index(f.kind), f.label.casefold()))


def word_counts(paths: Iterable[str]) -> Counter[str]:
    """Return how often each word occurs in the file names of ``paths``."""
    counts: Counter[str] = Counter()
    for path in paths:
        counts.update(set(key_of(PurePosixPath(path).stem)))
    return counts


def other_spellings(kind: NameKind, label: str, words: Mapping[str, int]) -> list[str]:
    """Return how ``words`` (of file names) write ``label`` differently.

    Names of several words written as one (``studiokuma``) and, for artists, with or
    without a usual ending (``rrosteksfm``, ``fireboxstudio``).
    """
    key = key_of(label)
    joined = "".join(key)
    if len(joined) <= SHORT_WORD:
        return []
    forms = [joined] if len(key) > 1 else []
    if kind is NameKind.ARTIST:
        forms += [joined + end for end in ARTIST_ENDINGS]
        forms += [
            joined.removesuffix(end)
            for end in ARTIST_ENDINGS
            if joined.endswith(end) and len(joined) - len(end) > SHORT_WORD
        ]
    return [f for f in forms if words.get(f)]


def bare_key(text: str) -> Key:
    """Return the words of ``text`` without a leading "the"."""
    key = key_of(text)
    return key[1:] if len(key) > 1 and key[0] == "the" else key


def closest_tag(label: str, tags: Mapping[str, str]) -> tuple[str, bool] | None:
    """Return the tag of ``tags`` (name → path) meant by ``label`` and whether it is a guess.

    Names that only differ in their separators or a leading "the" are the same one.
    """
    wanted = bare_key(label)
    best: tuple[float, str] | None = None
    for name, path in tags.items():
        key = bare_key(name)
        if key == wanted:
            return path, False
        score = SequenceMatcher(None, " ".join(key), " ".join(wanted)).ratio()
        if score >= SIMILARITY and (best is None or score > best[0]):
            best = score, path
    return (best[1], True) if best else None
