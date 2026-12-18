"""Prompt families: prompt texts that differ in a few places (``specs/prompt-familien.md``).

Two texts belong to one family from :data:`MIN_SIMILARITY` on: the Jaccard similarity of
their word pairs (lower case; LoRA tags and weights left out, a variant group ``{a|b}``
one word). Families are the connected texts (union-find). Up to :data:`PAIRWISE_UP_TO`
texts every pair is compared; above, one-permutation MinHash signatures sort the texts
into buckets (:data:`BANDS` bands of :data:`ROWS` bins, empty bins filled from the
next one) and a text is compared with at
most :data:`REPRESENTATIVES` texts of each of its buckets. Pure Python, no database.

Each family has a reference text (the most images, then the shortest); the others show
their :class:`Change` s against it, word by word (``difflib``).
"""

import difflib
import hashlib
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

#: Jaccard similarity of the word pairs from which two texts are one family
MIN_SIMILARITY = 0.4
#: texts up to which every pair is compared
PAIRWISE_UP_TO = 2000
#: rows (bins) per band of the signature; bands: :data:`BANDS`
ROWS = 2
BANDS = 32
#: texts of a bucket a new text is compared with at most
REPRESENTATIVES = 20

_LORA = re.compile(r"<\s*(?:lora|lyco|hypernet)\s*:[^>]*>", re.IGNORECASE)
_WEIGHT = re.compile(r":\s*-?\d+(?:\.\d+)?\s*(?=[)\]>}]|$)")
_WORD = re.compile(r"\{[^{}]*\|[^{}]*\}|[^\W_][\w'’-]*")
_MASK = (1 << 64) - 1


def prompt_words(text: str) -> list[str]:
    """Return the words of a prompt as written (a variant group ``{a|b}`` is one word)."""
    return _WORD.findall(_WEIGHT.sub("", _LORA.sub(" ", text)))


def shingles(words: Sequence[str]) -> frozenset[str]:
    """Return the word pairs of lower-case words (the words themselves for one word)."""
    if len(words) < 2:
        return frozenset(words)
    return frozenset(f"{a} {b}" for a, b in zip(words, words[1:], strict=False))


def similarity(a: frozenset[str], b: frozenset[str]) -> float:
    """Return the Jaccard similarity of two sets of word pairs."""
    union = len(a | b)
    return len(a & b) / union if union else 0.0


def _signature(pairs: Iterable[str]) -> list[tuple[int, int]]:
    """Return the one-permutation MinHash of word pairs, empty bins filled.

    Each pair is hashed once (BLAKE2b, the same in every run) into one of the bins; a
    bin keeps its smallest value. An empty bin takes the value of the next filled one
    with its distance (rotation), so short prompts get full signatures too.
    """
    size = BANDS * ROWS
    bins: list[int | None] = [None] * size
    for pair in pairs:
        value = int.from_bytes(hashlib.blake2b(pair.encode(), digest_size=8).digest())
        slot, rest = value % size, value // size
        current = bins[slot]
        if current is None or rest < current:
            bins[slot] = rest
    filled = [i for i, v in enumerate(bins) if v is not None]
    if not filled:
        return [(0, 0)] * size
    signature: list[tuple[int, int]] = []
    for i in range(size):
        j = next((f for f in filled if f >= i), filled[0])
        value = bins[j]
        assert value is not None
        signature.append((value, (j - i) % size))
    return signature


def _candidates(
    keys: Sequence[str], sets: Mapping[str, frozenset[str]]
) -> Iterable[tuple[str, str]]:
    """Return the pairs of texts worth comparing exactly."""
    if len(keys) <= PAIRWISE_UP_TO:
        for i, a in enumerate(keys):
            for b in keys[i + 1 :]:
                yield a, b
        return
    buckets: dict[tuple[int, tuple[tuple[int, int], ...]], list[str]] = {}
    for key in keys:
        signature = _signature(sets[key])
        for band in range(BANDS):
            part = tuple(signature[band * ROWS : (band + 1) * ROWS])
            members = buckets.setdefault((band, part), [])
            for other in members:
                yield other, key
            if len(members) < REPRESENTATIVES:
                members.append(key)


def find_families(words: Mapping[str, Sequence[str]]) -> list[list[str]]:
    """Return the families (two texts or more) among texts given by their words.

    ``words`` maps a text's key (its hash) to its words; families and their keys keep
    the order of ``words``.
    """
    keys = list(words)
    sets = {k: shingles([w.lower() for w in words[k]]) for k in keys}
    parent = {k: k for k in keys}

    def root(key: str) -> str:
        while parent[key] != key:
            parent[key] = parent[parent[key]]
            key = parent[key]
        return key

    checked: set[tuple[str, str]] = set()
    for a, b in _candidates(keys, sets):
        ra, rb = root(a), root(b)
        if ra == rb or (a, b) in checked:
            continue
        checked.add((a, b))
        if similarity(sets[a], sets[b]) >= MIN_SIMILARITY:
            parent[rb] = ra
    groups: dict[str, list[str]] = {}
    for key in keys:
        groups.setdefault(root(key), []).append(key)
    return [g for g in groups.values() if len(g) > 1]


@dataclass(frozen=True, slots=True)
class Change:
    """A place where a text differs from the reference (empty side: added or removed)."""

    before: str
    after: str


def changes(reference: Sequence[str], words: Sequence[str]) -> list[Change]:
    """Return how ``words`` differ from ``reference``, word by word, case ignored."""
    matcher = difflib.SequenceMatcher(
        a=[w.lower() for w in reference], b=[w.lower() for w in words], autojunk=False
    )
    return [
        Change(" ".join(reference[i1:i2]), " ".join(words[j1:j2]))
        for tag, i1, i2, j1, j2 in matcher.get_opcodes()
        if tag != "equal"
    ]
