"""The overviews of names as cards: artists, works (series) and characters.

``specs/artists.md`` and ``specs/serien-figuren.md``. An artist is a tag ``artist|<name>``,
a work the tag of an approved series name, a character the tag of an approved character
name (below its work). The images of a card are those with the tag or one of its sub-tags,
each once. Rejected images are counted apart and are never a cover, not even one chosen by
hand. Only the cover chosen by hand and pinning are stored, for every kind of card
(:class:`~yamm.apps.name_tagger.models.CatalogArtist`).
"""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum

from sqlalchemy import Select, delete, func, or_, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.name_tagger.matching import ARTIST_ROOT, KNOWN, Level, NameKind, rule_for
from yamm.apps.name_tagger.models import CatalogArtist, CatalogName
from yamm.apps.name_tagger.names import load_rules
from yamm.apps.thumbnail_viewer.models import (
    MEDIA_VIDEO,
    CatalogImage,
    CatalogImageTag,
    CatalogTag,
    CatalogTagClosure,
)

#: the top-level tag the artists are below (lower case)
ARTIST_TAG = ARTIST_ROOT.casefold()
#: most cover candidates offered at once
MAX_COVERS = 200


#: state of the names that give cards
APPROVED = "approved"


class CardKind(StrEnum):
    """What a card stands for."""

    ARTIST = "artist"
    SERIES = "series"
    CHARACTER = "character"


#: the folder levels of the name rules that hold a kind of card
_LEVELS: dict[CardKind, tuple[Level, ...]] = {
    CardKind.ARTIST: (NameKind.ARTIST,),
    CardKind.SERIES: (NameKind.SERIES, KNOWN),
    CardKind.CHARACTER: (NameKind.CHARACTER, KNOWN),
}


class ArtistError(Exception):
    """A change of a card that cannot be made."""


class UnknownArtist(ArtistError):
    """The tag is no card (no artist, no approved series or character name)."""


@dataclass(slots=True)
class Artist:
    """One card of the overview."""

    tag_id: int
    tag_path: str
    label: str
    #: other spellings of the names on the tag (without ``label``)
    spellings: list[str] = field(default_factory=list)
    #: a name of the list (tab "Namen") gives the tag
    named: bool = False
    #: images and videos that are not rejected, with sub-tags, each once
    images: int = 0
    videos: int = 0
    #: rated (at least one star) and not rejected
    rated: int = 0
    rejected: int = 0
    avg_rating: float | None = None
    last_imported: datetime | None = None
    cover_id: int | None = None
    #: the cover was chosen by hand (and is valid)
    cover_chosen: bool = False
    pinned_at: datetime | None = None
    #: the artist's folder by the name rules (the one with most of its images)
    folder: str | None = None
    kind: CardKind = CardKind.ARTIST
    #: characters of a work (its approved character names below it)
    characters: int = 0
    #: the work of a character (name of its parent tag), else ``None``
    work: str | None = None
    #: a character's parent tag is a work
    in_work: bool = False


@dataclass(slots=True)
class ArtistOverview:
    """All cards of a list and the number of names of that kind waiting for approval."""

    artists: list[Artist]
    proposed: int


# One row per artist: figures, the valid chosen cover and the cover by default (best
# rating, then newest; images before videos). ``:only`` limits it to one tag.
_APPROVED_TAGS = f"""
    SELECT tag_id FROM catalog_names
    WHERE kind = :name_kind AND state = '{APPROVED}' AND tag_id IS NOT NULL"""

#: the tags of each kind of card; ``:only`` (ids) and ``:parent`` (a work) narrow them
_CARDS = {
    CardKind.ARTIST: """
    SELECT t.id, t.path, t.name, t.parent_id
    FROM catalog_tags t
    JOIN catalog_tags top ON top.id = t.parent_id
    WHERE top.parent_id IS NULL AND lower(top.path) = :top""",
    CardKind.SERIES: f"""
    SELECT t.id, t.path, t.name, t.parent_id
    FROM catalog_tags t
    WHERE t.id IN ({_APPROVED_TAGS})""",
    CardKind.CHARACTER: f"""
    SELECT t.id, t.path, t.name, t.parent_id
    FROM catalog_tags t
    WHERE t.id IN ({_APPROVED_TAGS})
      AND (CAST(:parent AS integer) IS NULL OR t.parent_id = :parent)""",
}


def _overview_sql(kind: CardKind) -> str:
    """Return the query giving one row per card of ``kind``.

    A row holds the figures, the valid chosen cover and the cover by default (best rating,
    then newest; images before videos), the characters of a work and a character's work.
    """
    return f"""
WITH cards AS (
    SELECT * FROM ({_CARDS[kind]}) c
    WHERE CAST(:only AS integer[]) IS NULL OR c.id = ANY(:only)
),
members AS MATERIALIZED (
    SELECT m.tag_id, i.id, i.rejected, i.media_type = '{MEDIA_VIDEO}' AS video, i.rating,
        i.imported_at
    FROM (
        SELECT DISTINCT a.id AS tag_id, it.image_id
        FROM cards a
        JOIN catalog_tag_closure c ON c.ancestor_id = a.id
        JOIN catalog_image_tags it ON it.tag_id = c.descendant_id
    ) m
    JOIN catalog_images i ON i.id = m.image_id
),
figures AS (
    SELECT tag_id,
        count(*) FILTER (WHERE NOT rejected) AS images,
        count(*) FILTER (WHERE NOT rejected AND video) AS videos,
        count(*) FILTER (WHERE NOT rejected AND rating >= 1) AS rated,
        count(*) FILTER (WHERE rejected) AS rejected,
        avg(rating) FILTER (WHERE NOT rejected AND rating >= 1) AS avg_rating,
        max(imported_at) FILTER (WHERE NOT rejected) AS last_imported
    FROM members
    GROUP BY tag_id
),
best AS (
    SELECT DISTINCT ON (tag_id) tag_id, id AS image_id
    FROM members
    WHERE NOT rejected
    ORDER BY tag_id, video, rating DESC, imported_at DESC NULLS LAST, id DESC
),
characters AS (
    SELECT t.parent_id, count(*) AS n
    FROM catalog_tags t
    WHERE t.id IN (
        SELECT tag_id FROM catalog_names
        WHERE kind = '{NameKind.CHARACTER.value}' AND state = '{APPROVED}'
    )
    GROUP BY t.parent_id
),
works AS (
    SELECT tag_id FROM catalog_names
    WHERE kind = '{NameKind.SERIES.value}' AND state = '{APPROVED}' AND tag_id IS NOT NULL
)
SELECT a.id, a.path, a.name,
    coalesce(f.images, 0) AS images, coalesce(f.videos, 0) AS videos,
    coalesce(f.rated, 0) AS rated, coalesce(f.rejected, 0) AS rejected,
    f.avg_rating, f.last_imported,
    chosen.id AS chosen_id, b.image_id AS best_id, ca.pinned_at,
    coalesce(ch.n, 0) AS characters, parent.name AS work,
    a.parent_id IN (SELECT tag_id FROM works) AS in_work
FROM cards a
LEFT JOIN figures f ON f.tag_id = a.id
LEFT JOIN best b ON b.tag_id = a.id
LEFT JOIN catalog_artists ca ON ca.tag_id = a.id
LEFT JOIN members chosen ON chosen.tag_id = a.id AND chosen.id = ca.cover_id
    AND NOT chosen.rejected
LEFT JOIN characters ch ON ch.parent_id = a.id
LEFT JOIN catalog_tags parent ON parent.id = a.parent_id
"""


async def overview(
    session: AsyncSession,
    only: int | Sequence[int] | None = None,
    *,
    kind: CardKind = CardKind.ARTIST,
    parent: int | None = None,
) -> ArtistOverview:
    """Return the cards of ``kind``, sorted by name.

    ``only`` keeps the cards of these tags, ``parent`` the characters of that work.
    """
    ids = [only] if isinstance(only, int) else None if only is None else list(only)
    params = {
        "top": ARTIST_TAG,
        "only": ids,
        "parent": parent,
        "name_kind": NameKind(kind.value).value,
    }
    rows = (await session.execute(text(_overview_sql(kind)), params)).all()
    artists = [
        Artist(
            tag_id=row.id,
            tag_path=row.path,
            label=row.name,
            images=row.images,
            videos=row.videos,
            rated=row.rated,
            rejected=row.rejected,
            avg_rating=None if row.avg_rating is None else round(float(row.avg_rating), 2),
            last_imported=row.last_imported,
            cover_id=row.chosen_id or row.best_id,
            cover_chosen=row.chosen_id is not None,
            pinned_at=row.pinned_at,
            kind=kind,
            characters=row.characters if kind is CardKind.SERIES else 0,
            work=row.work if kind is CardKind.CHARACTER else None,
            in_work=bool(row.in_work) if kind is CardKind.CHARACTER else False,
        )
        for row in rows
    ]
    artists.sort(key=lambda a: a.label.casefold())
    by_id = {a.tag_id: a for a in artists}
    await _add_spellings(session, by_id)
    await _add_folders(session, by_id, kind)
    proposed = await session.scalar(
        select(func.count())
        .select_from(CatalogName)
        .where(CatalogName.kind == kind.value, CatalogName.state == "proposed")
    )
    return ArtistOverview(artists, proposed or 0)


async def works(session: AsyncSession) -> tuple[ArtistOverview, list[Artist]]:
    """Return the works and the characters whose parent tag is no work ("Ohne Werk")."""
    found = await overview(session, kind=CardKind.SERIES)
    loose = [c for c in (await overview(session, kind=CardKind.CHARACTER)).artists if not c.in_work]
    return found, loose


async def characters_of(session: AsyncSession, work: int) -> tuple[Artist, list[Artist]]:
    """Return the work ``work`` and its characters."""
    if await card_kind(session, work) is not CardKind.SERIES:
        raise UnknownArtist(f"tag {work} is no work")
    head = (await overview(session, work, kind=CardKind.SERIES)).artists[0]
    return head, (await overview(session, kind=CardKind.CHARACTER, parent=work)).artists


async def _add_spellings(session: AsyncSession, by_id: dict[int, Artist]) -> None:
    """Give each artist the label and spellings of the names on its tag."""
    if not by_id:
        return
    rows = await session.execute(
        select(CatalogName.tag_id, CatalogName.label, CatalogName.spellings)
        .where(CatalogName.tag_id.in_(by_id))
        .order_by(CatalogName.id)
    )
    for tag_id, label, spellings in rows:
        if (artist := by_id.get(tag_id or 0)) is None:
            continue
        artist.named = True
        seen = {artist.label.casefold(), *(s.casefold() for s in artist.spellings)}
        for word in (label, *spellings):
            if word.casefold() not in seen:
                seen.add(word.casefold())
                artist.spellings.append(word)


async def _add_folders(
    session: AsyncSession, by_id: dict[int, Artist], kind: CardKind = CardKind.ARTIST
) -> None:
    """Give each card the folder (by the rules) of its kind that holds most of its images.

    Artists and works take the first level of their kind, characters the deepest (in
    ``artists/<artist>/overwatch/mercy`` mercy, not overwatch).
    """
    wanted = _LEVELS[kind]
    rules = [r for r in await load_rules(session) if any(w in r.levels for w in wanted)]
    if not by_id or not rules:
        return
    rows = await session.execute(
        select(CatalogTagClosure.ancestor_id, CatalogImage.folder, func.count())
        .join(CatalogImageTag, CatalogImageTag.tag_id == CatalogTagClosure.descendant_id)
        .join(CatalogImage, CatalogImage.id == CatalogImageTag.image_id)
        .where(
            CatalogTagClosure.ancestor_id.in_(by_id),
            or_(*(CatalogImage.folder.startswith(f"{r.dir}/", autoescape=True) for r in rules)),
        )
        .group_by(CatalogTagClosure.ancestor_id, CatalogImage.folder)
    )
    counts: dict[int, Counter[str]] = {}
    for tag_id, folder, count in rows:
        hit = rule_for(rules, f"{folder}/_")
        if hit is None:
            continue
        rule, below = hit
        levels = [i for i, lv in enumerate(rule.levels) if lv in wanted and i < len(below)]
        if not levels:
            continue
        level = levels[-1] if kind is CardKind.CHARACTER else levels[0]
        own = "/".join([rule.dir, *below[: level + 1]])
        counts.setdefault(tag_id, Counter())[own] += count
    for tag_id, folders in counts.items():
        by_id[tag_id].folder = folders.most_common(1)[0][0]


async def card_kind(session: AsyncSession, tag_id: int) -> CardKind:
    """Return what the tag ``tag_id`` is a card of (artist, work or character)."""
    tag = await session.get(CatalogTag, tag_id)
    if tag is None:
        raise UnknownArtist(f"tag {tag_id} does not exist")
    parent = await session.get(CatalogTag, tag.parent_id) if tag.parent_id else None
    if parent is not None and parent.parent_id is None and parent.path.casefold() == ARTIST_TAG:
        return CardKind.ARTIST
    kinds = set(
        await session.scalars(
            select(CatalogName.kind).where(
                CatalogName.tag_id == tag_id, CatalogName.state == APPROVED
            )
        )
    )
    for kind in (CardKind.SERIES, CardKind.CHARACTER):
        if kind.value in kinds:
            return kind
    raise UnknownArtist(f"tag {tag_id} is no artist, work or character")


def _members(tag_id: int) -> Select[int]:
    """Return a select of the ids of the images with tag ``tag_id`` or a sub-tag."""
    return (
        select(CatalogImageTag.image_id)
        .join(CatalogTagClosure, CatalogTagClosure.descendant_id == CatalogImageTag.tag_id)
        .where(CatalogTagClosure.ancestor_id == tag_id)
    )


async def change(
    session: AsyncSession,
    tag_id: int,
    *,
    cover_id: int | None = None,
    reset_cover: bool = False,
    pinned: bool | None = None,
) -> Artist:
    """Choose (or reset) the cover of a card and/or pin or unpin it.

    The cover must carry the tag (or a sub-tag) and must not be rejected.
    """
    kind = await card_kind(session, tag_id)
    if cover_id is not None:
        ok = await session.scalar(
            select(func.count())
            .select_from(CatalogImage)
            .where(
                CatalogImage.id == cover_id,
                CatalogImage.rejected.is_(False),
                CatalogImage.id.in_(_members(tag_id)),
            )
        )
        if not ok:
            raise ArtistError(f"image {cover_id} is no image of this card or rejected")
    row = await session.get(CatalogArtist, tag_id)
    if row is None:
        await session.execute(insert(CatalogArtist).values(tag_id=tag_id).on_conflict_do_nothing())
        row = await session.get(CatalogArtist, tag_id)
        assert row is not None
    if cover_id is not None:
        row.cover_id = cover_id
    elif reset_cover:
        row.cover_id = None
    if pinned is True and row.pinned_at is None:
        row.pinned_at = datetime.now(UTC)
    elif pinned is False:
        row.pinned_at = None
    await session.flush()
    if row.cover_id is None and row.pinned_at is None:
        await session.execute(delete(CatalogArtist).where(CatalogArtist.tag_id == tag_id))
        await session.flush()
    session.expire_all()
    return (await overview(session, only=tag_id, kind=kind)).artists[0]


async def covers(session: AsyncSession, tag_id: int, limit: int = 60) -> list[int]:
    """Return images a card's cover can be chosen from: best rated, then newest."""
    await card_kind(session, tag_id)
    ids = await session.scalars(
        select(CatalogImage.id)
        .where(CatalogImage.rejected.is_(False), CatalogImage.id.in_(_members(tag_id)))
        .order_by(
            (CatalogImage.media_type == MEDIA_VIDEO),
            CatalogImage.rating.desc(),
            CatalogImage.imported_at.desc().nulls_last(),
            CatalogImage.id.desc(),
        )
        .limit(min(limit, MAX_COVERS))
    )
    return list(ids)
