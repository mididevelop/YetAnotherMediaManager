"""The artist overview: every tag right below ``artist`` with figures and a cover.

``specs/artists.md``. An artist is a tag ``artist|<name>``; its images are those with the
tag or one of its sub-tags, each once. Rejected images are counted apart and are never a
cover, not even one chosen by hand. Only the cover chosen by hand and pinning are stored
(:class:`~yamm.apps.name_tagger.models.CatalogArtist`).
"""

from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy import Select, delete, func, or_, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.name_tagger.matching import ARTIST_ROOT, NameKind, rule_for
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


class ArtistError(Exception):
    """An artist change that cannot be made."""


class UnknownArtist(ArtistError):
    """The tag is not an artist (not right below ``artist``)."""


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


@dataclass(slots=True)
class ArtistOverview:
    """All artists and the number of artist names waiting for approval."""

    artists: list[Artist]
    proposed: int


# One row per artist: figures, the valid chosen cover and the cover by default (best
# rating, then newest; images before videos). ``:only`` limits it to one tag.
_OVERVIEW = text(f"""
WITH artists AS (
    SELECT t.id, t.path, t.name
    FROM catalog_tags t
    JOIN catalog_tags top ON top.id = t.parent_id
    WHERE top.parent_id IS NULL AND lower(top.path) = :top
      AND (CAST(:only AS integer) IS NULL OR t.id = :only)
),
members AS MATERIALIZED (
    SELECT m.tag_id, i.id, i.rejected, i.media_type = '{MEDIA_VIDEO}' AS video, i.rating,
        i.imported_at
    FROM (
        SELECT DISTINCT a.id AS tag_id, it.image_id
        FROM artists a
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
)
SELECT a.id, a.path, a.name,
    coalesce(f.images, 0) AS images, coalesce(f.videos, 0) AS videos,
    coalesce(f.rated, 0) AS rated, coalesce(f.rejected, 0) AS rejected,
    f.avg_rating, f.last_imported,
    chosen.id AS chosen_id, b.image_id AS best_id, ca.pinned_at
FROM artists a
LEFT JOIN figures f ON f.tag_id = a.id
LEFT JOIN best b ON b.tag_id = a.id
LEFT JOIN catalog_artists ca ON ca.tag_id = a.id
LEFT JOIN members chosen ON chosen.tag_id = a.id AND chosen.id = ca.cover_id
    AND NOT chosen.rejected
""")


async def overview(session: AsyncSession, only: int | None = None) -> ArtistOverview:
    """Return all artists (or only the one of tag ``only``), sorted by name."""
    rows = (await session.execute(_OVERVIEW, {"top": ARTIST_TAG, "only": only})).all()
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
        )
        for row in rows
    ]
    artists.sort(key=lambda a: a.label.casefold())
    by_id = {a.tag_id: a for a in artists}
    await _add_spellings(session, by_id)
    await _add_folders(session, by_id)
    proposed = await session.scalar(
        select(func.count())
        .select_from(CatalogName)
        .where(CatalogName.kind == NameKind.ARTIST.value, CatalogName.state == "proposed")
    )
    return ArtistOverview(artists, proposed or 0)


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


async def _add_folders(session: AsyncSession, by_id: dict[int, Artist]) -> None:
    """Give each artist the artist folder (by the rules) that holds most of its images."""
    rules = [r for r in await load_rules(session) if NameKind.ARTIST in r.levels]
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
        level = rule.levels.index(NameKind.ARTIST)
        if len(below) > level:
            own = "/".join([rule.dir, *below[: level + 1]])
            counts.setdefault(tag_id, Counter())[own] += count
    for tag_id, folders in counts.items():
        by_id[tag_id].folder = folders.most_common(1)[0][0]


async def _artist_tag(session: AsyncSession, tag_id: int) -> CatalogTag:
    """Return the tag ``tag_id`` if it is an artist."""
    tag = await session.get(CatalogTag, tag_id)
    parent = await session.get(CatalogTag, tag.parent_id) if tag and tag.parent_id else None
    if (
        tag is None
        or parent is None
        or parent.parent_id is not None
        or parent.path.casefold() != ARTIST_TAG
    ):
        raise UnknownArtist(f"tag {tag_id} is not an artist")
    return tag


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
    """Choose (or reset) the cover of an artist and/or pin or unpin it.

    The cover must carry the tag (or a sub-tag) and must not be rejected.
    """
    await _artist_tag(session, tag_id)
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
            raise ArtistError(f"image {cover_id} is no image of this artist or rejected")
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
    return (await overview(session, only=tag_id)).artists[0]


async def covers(session: AsyncSession, tag_id: int, limit: int = 60) -> list[int]:
    """Return images an artist's cover can be chosen from: best rated, then newest."""
    await _artist_tag(session, tag_id)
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
