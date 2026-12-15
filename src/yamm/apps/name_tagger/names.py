"""The list of names of a catalog and the tags they give (``specs/namen.md``).

:func:`refresh` proposes new names from the folders of the rules and from the existing
tags, counts what every name matches and gives the images the tags of the *approved*
names. Such assignments have the source ``name``; every tag given is also noted in
``catalog_name_tags``, so one the user removes is not given again.

Approving, ignoring and changing names (:func:`approve`, :func:`set_aside`,
:func:`change`, :func:`merge`) only touches the names and what they gave; a following
:func:`refresh` gives the tags. The caller commits.
"""

import asyncio
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from sqlalchemy import delete, func, insert, or_, select, text, tuple_
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from yamm.apps.darktable_manager.tags import INTERNAL_PREFIX, ancestors
from yamm.apps.name_tagger.matching import (
    ARTIST_ROOT,
    KNOWN,
    Found,
    Key,
    Level,
    Match,
    Matcher,
    Name,
    NameKind,
    Rule,
    bare_key,
    closest_tag,
    counts_anywhere,
    discover,
    key_of,
    other_spellings,
    word_counts,
)
from yamm.apps.name_tagger.models import CatalogName, CatalogNameRule, CatalogNameTag
from yamm.apps.semantic_search.clusters import TAG_PARENT
from yamm.apps.thumbnail_viewer.models import (
    SOURCE_NAME,
    CatalogImage,
    CatalogImageTag,
    CatalogTag,
)
from yamm.apps.thumbnail_viewer.tagging import (
    TaggingError,
    ensure_tags,
    merge_tag,
    normalize_path,
    synonym_owners,
)
from yamm.shared.database import affected_rows
from yamm.shared.jobs import CancelToken
from yamm.shared.logging import get_logger

log = get_logger(__name__)

PROPOSED = "proposed"
APPROVED = "approved"
IGNORED = "ignored"

#: rows per statement
CHUNK = 5000
MAX_LEVELS = 6
#: folder names (any case) that usually hold one folder per artist
ARTIST_FOLDERS = frozenset({"artist", "artists"})
#: folders called like a series that make a level one of series, and their share of it
MIN_SERIES_FOLDERS = 5
MIN_SERIES_SHARE = 0.1
#: top-level tags that are no series, other or artist name themselves
_OWN_ROOTS = frozenset({ARTIST_ROOT, TAG_PARENT.casefold(), "darktable"})


class NamesError(ValueError):
    """A name or rule that does not work (the message says why)."""


class NameNotFoundError(LookupError):
    """Unknown name id."""


@dataclass(slots=True)
class NamesProgress:
    """What a run did."""

    phase: str = "reading"
    #: images looked at
    images: int = 0
    #: names found that were not in the list yet
    proposed: int = 0
    #: assignments added and images they went to
    assigned: int = 0
    tagged: int = 0


@dataclass(frozen=True, slots=True)
class Example:
    """An image whose path contains a name."""

    image_id: int
    path: str
    #: ``folder``, ``named`` or ``unsure``
    how: str


async def lock_names(session: AsyncSession) -> None:
    """Let only one transaction change the names (reading them stays possible)."""
    await session.execute(text("LOCK TABLE catalog_names IN SHARE ROW EXCLUSIVE MODE"))


# --- rules ---------------------------------------------------------------------------------


async def load_rules(session: AsyncSession) -> list[Rule]:
    """Return the folder rules by folder."""
    rows = await session.scalars(select(CatalogNameRule).order_by(CatalogNameRule.dir))
    return [Rule(r.dir, tuple(_level(x) for x in r.levels)) for r in rows]


def _level(text: str) -> Level:
    """Return the level stored as ``text``."""
    if text == KNOWN:
        return KNOWN
    return NameKind(text) if text else None


def check_rule(folder: str, levels: Sequence[str]) -> Rule:
    """Return the rule for ``folder``, or raise :class:`NamesError`."""
    folder = folder.strip().rstrip("/")
    if not folder.startswith("/"):
        raise NamesError(f"not an absolute folder below /: {folder!r}")
    try:
        kinds: list[Level] = [_level(level) for level in levels]
    except ValueError as exc:
        raise NamesError(str(exc)) from None
    while kinds and kinds[-1] is None:
        kinds.pop()
    if not kinds or len(kinds) > MAX_LEVELS:
        raise NamesError(f"{folder}: say what one of the first {MAX_LEVELS} levels is")
    if NameKind.OTHER in kinds:
        raise NamesError(f"{folder}: a level is an artist, a series, a character or known")
    if (
        NameKind.CHARACTER in kinds
        and NameKind.SERIES not in kinds[: kinds.index(NameKind.CHARACTER)]
    ):
        raise NamesError(f"{folder}: characters need a series level above them")
    return Rule(folder, tuple(kinds))


async def set_rules(session: AsyncSession, rules: Sequence[Rule]) -> None:
    """Replace the folder rules."""
    if len({r.dir for r in rules}) != len(rules):
        raise NamesError("the same folder twice")
    await session.execute(delete(CatalogNameRule))
    session.add_all(CatalogNameRule(dir=r.dir, levels=[k or "" for k in r.levels]) for r in rules)
    await session.flush()


async def suggested_rules(session: AsyncSession) -> list[Rule]:
    """Return rules for folders that look like it and have none yet.

    These are the outermost folders called ``artists`` and folders with a level on which
    many folders are called like a series among the tags, outside of those with a rule.
    """
    known = await load_rules(session)
    folders = list(await session.scalars(select(CatalogImage.folder).distinct()))
    tags = (await tag_paths(session)).values()
    series = {p.split("|")[0] for p in tags if "|" in p} - {ARTIST_ROOT, TAG_PARENT}
    characters = {p.split("|")[1] for p in tags if "|" in p and p.split("|")[0] in series}
    dirs = {r.dir for r in known}
    artists = [r for r in _artist_rules(folders) if r.dir not in dirs]
    taken = [r.dir for r in (*known, *artists)]
    return [*artists, *series_rules(folders, series, characters, taken)]


def series_rules(
    folders: Iterable[str],
    series: Iterable[str],
    characters: Iterable[str],
    taken: Iterable[str] = (),
) -> list[Rule]:
    """Return rules for the outermost folders with a level of series folders.

    Folders in or above those ``taken`` by another rule are left out. A level counts when
    at least :data:`MIN_SERIES_FOLDERS` different folders on it, and
    :data:`MIN_SERIES_SHARE` of them, are called like one of the ``series``.
    """
    taken = tuple(taken)
    above = {d[:at] for d in taken for at, char in enumerate(d) if char == "/"}
    series_keys = {bare_key(s) for s in series}
    character_keys = {bare_key(c) for c in characters}
    levels: dict[tuple[str, int], set[Key]] = defaultdict(set)
    for folder in folders:
        if f"{folder}/".startswith(tuple(f"{d}/" for d in taken)):
            continue
        parts = folder.split("/")
        for root in range(2, len(parts)):
            for depth in range(min(MAX_LEVELS, len(parts) - root)):
                levels["/".join(parts[:root]), depth].add(bare_key(parts[root + depth]))
    rules: dict[str, Rule] = {}
    for (root, depth), keys in sorted(levels.items()):
        if root in above:
            continue
        hits = len(keys & series_keys)
        if hits < MIN_SERIES_FOLDERS or hits < MIN_SERIES_SHARE * len(keys):
            continue
        if any(root == r or root.startswith(f"{r}/") for r in rules):
            continue
        below = (NameKind.CHARACTER,) if levels[root, depth + 1] & character_keys else ()
        rules[root] = Rule(root, (*(None,) * depth, NameKind.SERIES, *below))
    return list(rules.values())


def _artist_rules(folders: Iterable[str]) -> list[Rule]:
    roots = set()
    for folder in folders:
        parts = folder.split("/")
        for at, part in enumerate(parts[:-1]):  # something must lie below it
            if part.casefold() in ARTIST_FOLDERS:
                roots.add("/".join(parts[: at + 1]))
                break
    return [Rule(root, (NameKind.ARTIST, KNOWN, KNOWN)) for root in sorted(roots)]


# --- paths of names ------------------------------------------------------------------------


def path_of(name: CatalogName, names: Mapping[int, CatalogName], tags: Mapping[int, str]) -> str:
    """Return the path of the tag ``name`` has or would get."""
    if name.tag_id is not None and name.tag_id in tags:
        return tags[name.tag_id]
    if name.tag_path:
        return name.tag_path
    label = name.label.replace("|", "/")
    if name.kind == NameKind.ARTIST:
        return f"{ARTIST_ROOT}|{label}"
    series = names.get(name.series_id) if name.series_id is not None else None
    return f"{path_of(series, names, tags)}|{label}" if series is not None else label


def _name(row: CatalogName) -> Name:
    return Name(
        row.id,
        NameKind(row.kind),
        (row.label, *row.spellings),
        row.series_id,
        row.anywhere,
        approved=row.state == APPROVED,
        ignored=row.state == IGNORED,
    )


async def all_names(session: AsyncSession) -> dict[int, CatalogName]:
    """Return every name by id."""
    return {n.id: n for n in await session.scalars(select(CatalogName).order_by(CatalogName.id))}


async def tag_paths(session: AsyncSession) -> dict[int, str]:
    """Return the path of every tag by id."""
    rows = await session.execute(select(CatalogTag.id, CatalogTag.path))
    return {tag_id: path for tag_id, path in rows}


def taken_over(name: CatalogName, tags: Mapping[int, str]) -> int | None:
    """Return the top-level tag without sub-tags that approving artist ``name`` merges."""
    if name.kind != NameKind.ARTIST or name.state == APPROVED:
        return None
    keys = {key_of(w) for w in (name.label, *name.spellings)}
    parents = {p.split("|", 1)[0].casefold() for p in tags.values() if "|" in p}
    for tag_id, path in tags.items():
        if "|" not in path and key_of(path) in keys and path.casefold() not in parents:
            return tag_id
    return None


# --- proposing -----------------------------------------------------------------------------


class _Proposer:
    """Adds names for what the folders and tags give and the list does not know."""

    def __init__(
        self,
        session: AsyncSession,
        names: dict[int, CatalogName],
        tags: Mapping[int, str],
        words: Mapping[str, int],
    ) -> None:
        self.session = session
        self.names = names
        self.tags = tags
        self.words = words
        self.added = 0
        #: name → path of the tags directly below a path (``""``: top level)
        self.below: dict[str, dict[str, str]] = defaultdict(dict)
        for path in tags.values():
            parent, _, name = path.rpartition("|")
            if path.casefold() not in _OWN_ROOTS:
                self.below[parent.casefold()][name] = path
        self.known: dict[tuple[str, int | None, Key], CatalogName] = {}
        self.paths: set[str] = set()
        for row in names.values():
            self._remember(row)

    def _remember(self, row: CatalogName) -> None:
        for word in (row.label, *row.spellings):
            self.known.setdefault((row.kind, row.series_id, key_of(word)), row)
        self.paths.add(path_of(row, self.names, self.tags).casefold())

    async def _add(
        self,
        kind: NameKind,
        label: str,
        spellings: Iterable[str],
        series: CatalogName | None = None,
        tag: tuple[str, bool] | None = None,
    ) -> CatalogName:
        series_id = series.id if series is not None else None
        kept: dict[Key, str] = {}
        for word in (*spellings, *other_spellings(kind, label, self.words)):
            key = key_of(word)
            if key and key != key_of(label) and (kind, series_id, key) not in self.known:
                kept.setdefault(key, word)
        row = CatalogName(
            kind=kind,
            label=label,
            spellings=list(kept.values()),
            series_id=series_id,
            tag_path=tag[0] if tag else None,
            similar=tag[1] if tag else False,
            state=PROPOSED,
            anywhere=counts_anywhere(kind, (label,)),
        )
        self.session.add(row)
        await self.session.flush()
        self.names[row.id] = row
        self._remember(row)
        self.added += 1
        return row

    async def from_folder(self, found: Found) -> None:
        series = None
        if found.series is not None:
            series = self.known.get((NameKind.SERIES, None, found.series))
            if series is None:
                return
        series_id = series.id if series is not None else None
        words = (found.label, *found.spellings)
        if any((found.kind, series_id, key_of(w)) in self.known for w in words):
            return
        if found.kind is NameKind.ARTIST:
            parent = ARTIST_ROOT
        else:
            parent = path_of(series, self.names, self.tags) if series is not None else ""
        tag = closest_tag(found.label, self.below.get(parent.casefold(), {}))
        await self._add(found.kind, found.label, found.spellings, series, tag)

    async def from_tag(self, path: str, synonyms: Sequence[str]) -> None:
        root, *rest = path.split("|")
        if path.casefold() in self.paths or root.casefold() in _OWN_ROOTS - {ARTIST_ROOT}:
            return
        key = key_of(path.rpartition("|")[2])
        if not key:
            return
        series = None
        if root.casefold() == ARTIST_ROOT:
            if len(rest) != 1:
                return
            kind = NameKind.ARTIST
        elif rest:
            kind = NameKind.CHARACTER
            series = next(
                (
                    n
                    for n in self.names.values()
                    if n.kind == NameKind.SERIES
                    and path_of(n, self.names, self.tags).casefold() == root.casefold()
                ),
                None,
            ) or self.known.get((NameKind.SERIES, None, key_of(root)))
            if series is None:
                return
        elif self.below.get(root.casefold()):
            kind = NameKind.SERIES
        else:
            # a plain tag that an artist or a series of that name takes over
            if any((k, None, key) in self.known for k in (NameKind.ARTIST, NameKind.SERIES)):
                return
            kind = NameKind.OTHER
        series_id = series.id if series is not None else None
        if (kind, series_id, key) not in self.known:
            await self._add(kind, path.rpartition("|")[2], synonyms, series, (path, False))


async def _propose(
    session: AsyncSession,
    names: dict[int, CatalogName],
    rules: Sequence[Rule],
    tags: Mapping[int, str],
    paths: Sequence[str],
) -> int:
    found, words = await asyncio.to_thread(lambda: (discover(paths, rules), word_counts(paths)))
    proposer = _Proposer(session, names, tags, words)
    for item in found:
        await proposer.from_folder(item)
    rows = await session.execute(
        select(CatalogTag.path, CatalogTag.synonyms)
        .where(~CatalogTag.path.startswith(INTERNAL_PREFIX))
        .order_by(CatalogTag.depth, CatalogTag.path)
    )
    for path, synonyms in rows.all():
        await proposer.from_tag(path, synonyms)
    return proposer.added


# --- giving tags ---------------------------------------------------------------------------


def _wanted(
    matches: Mapping[int, Match], tag_of: Mapping[int, int], above: Mapping[int, frozenset[int]]
) -> dict[int, set[int]]:
    """Return the tags of the approved names per image, without those a sub-tag implies."""
    wanted = {}
    for image_id, match in matches.items():
        tags = {tag_of[n] for n in match.sure if n in tag_of}
        implied = {a for t in tags for a in above[t]}
        if tags:
            wanted[image_id] = tags - implied
    return wanted


async def _give(
    session: AsyncSession, matches: Mapping[int, Match], names: Iterable[CatalogName]
) -> tuple[int, int]:
    """Give the tags of the approved names; return the assignments and images."""
    tag_of = {n.id: n.tag_id for n in names if n.state == APPROVED and n.tag_id is not None}
    if not tag_of:
        return 0, 0
    tags = await tag_paths(session)
    ids = {path: tag_id for tag_id, path in tags.items()}
    above = {
        tag_id: frozenset(ids[a] for a in ancestors(path) if a in ids)
        for tag_id, path in tags.items()
    }
    wanted = await asyncio.to_thread(_wanted, matches, tag_of, above)
    noted = {(i, t) for i, t in await session.execute(
        select(CatalogNameTag.image_id, CatalogNameTag.tag_id)
    )}  # fmt: skip
    has: dict[int, set[int]] = defaultdict(set)
    given: dict[int, set[int]] = defaultdict(set)
    for image_id, tag_id, source in await session.execute(
        select(CatalogImageTag.image_id, CatalogImageTag.tag_id, CatalogImageTag.source)
    ):
        has[image_id] |= {tag_id, *above[tag_id]}
        if source == SOURCE_NAME:
            given[image_id].add(tag_id)
    new = [(i, t) for i, ts in wanted.items() for t in ts if (i, t) not in noted]
    add = [(i, t) for i, t in new if t not in has[i]]
    # a series given earlier gives way to the character now known
    stale = [
        (i, old)
        for i, ts in wanted.items()
        for old in given[i] & {a for t in ts for a in above[t]}
        if any(t in has[i] or (i, t) not in noted for t in ts if old in above[t])
    ]
    for start in range(0, len(stale), CHUNK):
        pairs = stale[start : start + CHUNK]
        await session.execute(
            delete(CatalogImageTag).where(
                tuple_(CatalogImageTag.image_id, CatalogImageTag.tag_id).in_(pairs),
                CatalogImageTag.source == SOURCE_NAME,
            )
        )
        await session.execute(
            delete(CatalogNameTag).where(
                tuple_(CatalogNameTag.image_id, CatalogNameTag.tag_id).in_(pairs)
            )
        )
    for start in range(0, len(new), CHUNK):
        rows = [{"image_id": i, "tag_id": t} for i, t in new[start : start + CHUNK]]
        await session.execute(insert(CatalogNameTag), rows)
    for start in range(0, len(add), CHUNK):
        rows = [
            {"image_id": i, "tag_id": t, "source": SOURCE_NAME}
            for i, t in add[start : start + CHUNK]
        ]
        await session.execute(insert(CatalogImageTag), rows)
    return len(add), len({i for i, _ in add})


async def _count(
    session: AsyncSession, matches: Iterable[Match], names: Iterable[CatalogName]
) -> None:
    sure: Counter[int] = Counter()
    named: Counter[int] = Counter()
    unsure: Counter[int] = Counter()
    for match in matches:
        sure.update(match.sure)
        named.update(match.named)
        unsure.update(match.unsure)
    for name in names:
        name.images, name.elsewhere, name.unsure = sure[name.id], named[name.id], unsure[name.id]
    await session.flush()


async def refresh(
    session_factory: async_sessionmaker[AsyncSession],
    progress: NamesProgress | None = None,
    cancel: CancelToken | None = None,
) -> NamesProgress:
    """Propose new names, count all and give the tags of the approved ones."""
    progress = progress or NamesProgress()

    def check() -> None:
        if cancel is not None:
            cancel.check()

    async with session_factory() as session:
        await lock_names(session)
        rules = await load_rules(session)
        rows = await session.execute(select(CatalogImage.id, CatalogImage.path))
        images = {image_id: path for image_id, path in rows}
        progress.images = len(images)
        names = await all_names(session)
        for name in names.values():
            if name.state == APPROVED and name.tag_id is None:  # its tag was deleted
                name.state = PROPOSED
        await session.flush()
        check()
        progress.phase = "proposing"
        progress.proposed = await _propose(
            session, names, rules, await tag_paths(session), list(images.values())
        )
        check()
        progress.phase = "matching"
        matcher = Matcher([_name(n) for n in names.values()], rules)
        matches = await asyncio.to_thread(
            lambda: {i: m for i, p in images.items() if (m := matcher.match(p)) != Match()}
        )
        await _count(session, matches.values(), names.values())
        check()
        progress.phase = "tagging"
        progress.assigned, progress.tagged = await _give(session, matches, names.values())
        await session.commit()
    progress.phase = "done"
    log.info("names: %s", progress)
    return progress


# --- changing names ------------------------------------------------------------------------


async def _get(session: AsyncSession, ids: Iterable[int]) -> list[CatalogName]:
    wanted = sorted(set(ids))
    rows = {n.id: n for n in await session.scalars(
        select(CatalogName).where(CatalogName.id.in_(wanted))
    )}  # fmt: skip
    if missing := [i for i in wanted if i not in rows]:
        raise NameNotFoundError(f"unknown names: {missing[:10]}")
    return list(rows.values())


async def _add_synonyms(session: AsyncSession, names: Iterable[CatalogName]) -> None:
    """Make the spellings synonyms of the names' tags, unless they mean another tag."""
    owners = {word: tag.id for word, tag in (await synonym_owners(session)).items()}
    tags = {t.id: t for t in await session.scalars(select(CatalogTag))}
    taken = {t.name.casefold() for t in tags.values()}
    for name in names:
        tag = tags.get(name.tag_id) if name.tag_id is not None else None
        if tag is None or name.kind == NameKind.OTHER:
            continue
        for word in (name.label, *name.spellings):
            word = " ".join(word.replace("|", "/").split())
            if word.casefold() not in taken and word.casefold() not in owners:
                owners[word.casefold()] = tag.id
                tag.synonyms = [*tag.synonyms, word]
    await session.flush()


async def approve(session: AsyncSession, ids: Iterable[int]) -> list[CatalogName]:
    """Approve names: create their tags (and approve the series of characters).

    A top-level tag called like an approved artist is merged into the artist's tag.
    """
    await lock_names(session)
    chosen = {n.id: n for n in await _get(session, ids)}
    names = await all_names(session)
    for name in list(chosen.values()):
        series = names.get(name.series_id) if name.series_id is not None else None
        if series is not None and series.state == PROPOSED:
            chosen[series.id] = series
    tags = await tag_paths(session)
    over = {n.id: taken_over(n, tags) for n in chosen.values()}
    try:
        paths = {n.id: normalize_path(path_of(n, names, tags)) for n in chosen.values()}
        made = await ensure_tags(session, list(paths.values()))
    except TaggingError as exc:
        raise NamesError(str(exc)) from exc
    for name_id, tag in zip(paths, made, strict=True):
        name = chosen[name_id]
        name.tag_id, name.state, name.similar = tag.id, APPROVED, False
    await session.flush()
    for name_id, old in over.items():
        tag_id = chosen[name_id].tag_id
        if old is not None and tag_id is not None and old != tag_id:
            await merge_tag(session, old, tag_id)
    await _add_synonyms(session, chosen.values())
    return list(chosen.values())


async def take_back(session: AsyncSession, names: Iterable[CatalogName]) -> int:
    """Remove the assignments ``names`` gave; return how many.

    Tags given by hand (or also by hand) stay, as do those another approved name gives.
    What the user had removed stays noted, so it does not return with a later approval.
    """
    rows = [n for n in names if n.tag_id is not None]
    mine = {n.id for n in rows}
    shared = set(
        await session.scalars(
            select(CatalogName.tag_id).where(
                CatalogName.tag_id.is_not(None),
                CatalogName.state == APPROVED,
                CatalogName.id.not_in(mine),
            )
        )
    )
    tag_ids = {n.tag_id for n in rows if n.tag_id is not None} - shared
    for name in rows:
        name.tag_id = None
    await session.flush()
    if not tag_ids:
        return 0
    still = select(CatalogImageTag.image_id).where(
        CatalogImageTag.image_id == CatalogNameTag.image_id,
        CatalogImageTag.tag_id == CatalogNameTag.tag_id,
    )
    await session.execute(
        delete(CatalogNameTag)
        .where(CatalogNameTag.tag_id.in_(tag_ids), still.exists())
        .execution_options(synchronize_session=False)
    )
    removed = await session.execute(
        delete(CatalogImageTag)
        .where(CatalogImageTag.tag_id.in_(tag_ids), CatalogImageTag.source == SOURCE_NAME)
        .execution_options(synchronize_session=False)
    )
    return affected_rows(removed)


async def _keep_paths(session: AsyncSession, rows: Iterable[CatalogName]) -> None:
    """Remember the tag paths of approved names where the user renamed or moved the tag."""
    names, tags = await all_names(session), await tag_paths(session)
    for name in rows:
        if name.tag_id is None or name.tag_id not in tags:
            continue
        label = name.label.replace("|", "/")
        series = names.get(name.series_id) if name.series_id is not None else None
        usual = f"{ARTIST_ROOT}|{label}" if name.kind == NameKind.ARTIST else label
        if series is not None:
            usual = f"{path_of(series, names, tags)}|{label}"
        path = tags[name.tag_id]
        name.tag_path = None if path.casefold() == usual.casefold() else path


async def set_aside(session: AsyncSession, ids: Iterable[int], state: str) -> int:
    """Ignore names (or propose them again); return the assignments taken back."""
    await lock_names(session)
    rows = await _get(session, ids)
    await _keep_paths(session, rows)
    removed = await take_back(session, rows)
    for name in rows:
        name.state = state
    await session.flush()
    return removed


async def forget(session: AsyncSession, ids: Iterable[int]) -> int:
    """Drop proposed and ignored names; the next run proposes those it still finds.

    For names left over from a rule that was changed. Approved names stay, and a series
    whose characters stay is only proposed again. Returns the number of names dropped.
    """
    await lock_names(session)
    rows = [n for n in await _get(session, ids) if n.state != APPROVED]
    needed = set(
        await session.scalars(
            select(CatalogName.series_id).where(
                CatalogName.id.not_in([n.id for n in rows]), CatalogName.series_id.is_not(None)
            )
        )
    )
    dropped = [n.id for n in rows if n.id not in needed]
    for name in rows:
        if name.id in needed:
            name.state = PROPOSED
    await session.flush()
    await session.execute(
        delete(CatalogName)
        .where(CatalogName.id.in_(dropped))
        .execution_options(synchronize_session=False)
    )
    session.expire_all()
    return len(dropped)


@dataclass(frozen=True, slots=True)
class NameChange:
    """New values of a name (``None``: unchanged)."""

    kind: NameKind | None = None
    label: str | None = None
    spellings: tuple[str, ...] | None = None
    series_id: int | None = None
    #: blank: the tag made from kind, series and label
    tag_path: str | None = None
    anywhere: bool | None = None


def _clean(words: Iterable[str]) -> list[str]:
    kept: dict[Key, str] = {}
    for word in words:
        word = " ".join(word.split())
        if key := key_of(word):
            kept.setdefault(key, word)
    return list(kept.values())


async def _check_unique(session: AsyncSession, name: CatalogName) -> None:
    keys = {key_of(w) for w in (name.label, *name.spellings)}
    for other in (await all_names(session)).values():
        if other is name or (other.kind, other.series_id) != (name.kind, name.series_id):
            continue
        for word in (other.label, *other.spellings):
            if key_of(word) in keys:
                raise NamesError(f"{word!r} belongs to {other.label!r}: merge the two instead")


async def _check_series(session: AsyncSession, name: CatalogName) -> None:
    if name.kind != NameKind.CHARACTER:
        name.series_id = None
        return
    series = await session.get(CatalogName, name.series_id) if name.series_id else None
    if series is None or series.kind != NameKind.SERIES:
        raise NamesError("a character needs its series")


async def change(session: AsyncSession, name_id: int, new: NameChange) -> CatalogName:
    """Change a name; an approved one gives its tags anew (with the next run).

    A renamed name keeps its old label as a spelling, so its folder still belongs to it.
    """
    await lock_names(session)
    (name,) = await _get(session, [name_id])
    if new.kind is not None and new.kind != name.kind and name.kind == NameKind.SERIES:
        below = select(func.count()).where(CatalogName.series_id == name.id)
        if await session.scalar(below):
            raise NamesError(f"{name.label!r} has characters, it stays a series")
    await _keep_paths(session, [name])
    approved = name.state == APPROVED
    label = " ".join(new.label.split()) if new.label is not None else name.label
    if not key_of(label):
        raise NamesError("a name needs a letter or digit")
    spellings = new.spellings if new.spellings is not None else tuple(name.spellings)
    if key_of(label) != key_of(name.label):
        spellings = (*spellings, name.label)
    path = name.tag_path
    if new.tag_path is not None:
        try:
            path = normalize_path(new.tag_path) if new.tag_path.strip() else None
        except TaggingError as exc:
            raise NamesError(str(exc)) from exc
    with session.no_autoflush:
        name.kind = new.kind or name.kind
        name.series_id = new.series_id if new.series_id is not None else name.series_id
        name.spellings = [w for w in _clean(spellings) if key_of(w) != key_of(label)]
        name.label = label
        await _check_series(session, name)
        await _check_unique(session, name)
        name.tag_path = path
        name.similar = name.similar and new.tag_path is None
        if new.anywhere is not None:
            name.anywhere = new.anywhere
    if approved:
        await take_back(session, [name])
        await approve(session, [name.id])
    await session.flush()
    return name


async def add(
    session: AsyncSession, kind: NameKind, label: str, series_id: int | None, state: str
) -> CatalogName:
    """Add a name by hand, proposed or ignored (ignored ones keep shorter names away)."""
    await lock_names(session)
    label = " ".join(label.split())
    if not key_of(label):
        raise NamesError("a name needs a letter or digit")
    name = CatalogName(
        kind=kind,
        label=label,
        spellings=[],
        series_id=series_id,
        state=state,
        anywhere=counts_anywhere(kind, (label,)),
    )
    await _check_series(session, name)
    await _check_unique(session, name)
    session.add(name)
    await session.flush()
    return name


async def merge(session: AsyncSession, source_id: int, target_id: int) -> CatalogName:
    """Make ``source`` another spelling of ``target``; its characters move along."""
    await lock_names(session)
    if source_id == target_id:
        raise NamesError("a name cannot be merged into itself")
    rows = {n.id: n for n in await _get(session, [source_id, target_id])}
    source, target = rows[source_id], rows[target_id]
    if (source.kind, source.series_id) != (target.kind, target.series_id):
        raise NamesError("only names of the same kind (and series) can be merged")
    words = [*target.spellings, source.label, *source.spellings]
    await take_back(session, [source])
    mine = {
        key_of(w): n
        for n in await session.scalars(
            select(CatalogName).where(CatalogName.series_id == target.id)
        )
        for w in (n.label, *n.spellings)
    }
    for character in list(
        await session.scalars(select(CatalogName).where(CatalogName.series_id == source.id))
    ):
        same = next(
            (n for w in (character.label, *character.spellings) if (n := mine.get(key_of(w)))), None
        )
        await take_back(session, [character])
        if same is None:
            character.series_id = target.id
            character.tag_path = None
            if character.state == APPROVED:
                character.state = PROPOSED
        else:
            same.spellings = [
                w
                for w in _clean([*same.spellings, character.label, *character.spellings])
                if key_of(w) != key_of(same.label)
            ]
            await session.delete(character)
    await session.flush()
    await session.execute(delete(CatalogName).where(CatalogName.id == source.id))
    target.spellings = [w for w in _clean(words) if key_of(w) != key_of(target.label)]
    await session.flush()
    if target.state == APPROVED:
        await _add_synonyms(session, [target])
    return target


async def examples(session: AsyncSession, name_id: int, limit: int = 12) -> list[Example]:
    """Return images with the name in their path: unsure ones first, spread evenly."""
    (row,) = await _get(session, [name_id])
    name = _name(row)
    longest = {max(key, key=len) for key in name.keys}
    images = (
        await session.execute(
            select(CatalogImage.id, CatalogImage.path)
            .where(or_(*(CatalogImage.path.icontains(w, autoescape=True) for w in longest)))
            .order_by(CatalogImage.path)
        )
    ).all()
    matcher = Matcher(
        [_name(n) for n in (await all_names(session)).values()], await load_rules(session)
    )

    def look() -> dict[str, list[Example]]:
        found: dict[str, list[Example]] = {"unsure": [], "named": [], "folder": []}
        for image_id, path in images:
            match = matcher.match(path)
            for how in found:
                if name.id in getattr(match, how):
                    found[how].append(Example(image_id, path, how))
        return found

    result: list[Example] = []
    for group in (await asyncio.to_thread(look)).values():
        step = max(1, len(group) // max(1, limit // 3))
        result += group[::step][: max(1, limit // 3)]
    return result


async def any_names(session: AsyncSession) -> bool:
    """Whether names are in use here (the first run is started by hand)."""
    return await session.scalar(select(CatalogName.id).limit(1)) is not None
