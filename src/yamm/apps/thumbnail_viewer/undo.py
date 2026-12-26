"""Take back changes to catalog images (``specs/rueckgaengig.md``).

Edits (rating, reject flag, color labels, text fields), tag changes, pastes and removals
from the catalog are recorded in ``catalog_undo`` in the transaction of the change:

* an edit, tag change or paste keeps, per image, the fields and tag assignments it
  changed, before and after (:func:`capture` before and after the change, then
  :func:`record_changes`);
* a removal keeps everything the image row takes along: the row itself, its tags (with
  their source), its prompt link, variant group and SigLIP vector
  (:func:`record_removal`, before the rows are deleted).

:func:`undo` restores a field or tag only where it still has the value the change gave
it, so a later change is never overwritten; such images count as skipped. A removed
image comes back with its id unless its path is in the catalog again. Entries expire
after :data:`KEEP_DAYS` and beyond the newest :data:`KEEP_ENTRIES`.
"""

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import Integer, bindparam, delete, func, insert, select, text, tuple_, update
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.thumbnail_viewer.models import (
    GPS_FIELDS,
    TEXT_FIELDS,
    CatalogImage,
    CatalogImageTag,
    CatalogTag,
    CatalogUndo,
    CatalogUndoItem,
)
from yamm.apps.thumbnail_viewer.series import prune_series
from yamm.apps.thumbnail_viewer.tagging import ensure_tags
from yamm.shared.database import affected_rows
from yamm.shared.db_maintenance import UNDO_KEEP_DAYS
from yamm.shared.logging import get_logger

log = get_logger(__name__)

ACTION_EDIT = "edit"
ACTION_TAGGING = "tagging"
ACTION_PASTE = "paste"
ACTION_REMOVE = "remove"
#: entries older than this many days are dropped (also by the database maintenance)
KEEP_DAYS = UNDO_KEEP_DAYS
#: and beyond this many, the oldest first
KEEP_ENTRIES = 200
#: the position fields: set and taken back only together (``specs/gps.md``)
LOCATION_FIELDS = (*GPS_FIELDS, "gps_source")
#: the image fields an edit, paste or position change changes
FIELDS = ("rating", "rejected", "color_labels", *TEXT_FIELDS, *LOCATION_FIELDS)
#: key of the tag assignments (``[path, source]`` pairs) in a state
TAGS = "tags"

_FIELD_NAMES = {
    "rating": "Bewertung",
    "rejected": "Abgelehnt",
    "color_labels": "Farbmarken",
    "title": "Titel",
    "description": "Beschreibung",
    "creator": "Urheber",
    "publisher": "Herausgeber",
    "rights": "Rechte",
    "notes": "Notizen",
    **dict.fromkeys(LOCATION_FIELDS, "Ort"),
}
_IDS = bindparam("ids", type_=ARRAY(Integer))

type ImageState = dict[str, Any]


class UndoError(Exception):
    """The entry cannot be taken back."""


class UndoNotFoundError(UndoError):
    """There is no such entry (never, or expired)."""


@dataclass(frozen=True, slots=True)
class UndoResult:
    """What taking an entry back did."""

    action: str
    #: images restored (all of their recorded changes, or brought back)
    restored: int
    #: images left as they are because they changed since (or their path is back)
    skipped: int
    #: ids of the images touched, for the caller to refresh
    image_ids: list[int]


# --- recording ---------------------------------------------------------------------------


async def capture(session: AsyncSession, image_ids: Sequence[int]) -> dict[int, ImageState]:
    """Return the editable fields and tag assignments of the images, by id."""
    ids = sorted(set(image_ids))
    if not ids:
        return {}
    columns = [CatalogImage.id, *(getattr(CatalogImage, f) for f in FIELDS)]
    states: dict[int, ImageState] = {}
    for image_id, *values in await session.execute(
        select(*columns).where(CatalogImage.id.in_(ids))
    ):
        state: ImageState = dict(zip(FIELDS, values, strict=True))
        state["color_labels"] = sorted(state["color_labels"] or [])
        state[TAGS] = set()
        states[image_id] = state
    tags = await session.execute(
        select(CatalogImageTag.image_id, CatalogTag.path, CatalogImageTag.source)
        .join(CatalogTag, CatalogTag.id == CatalogImageTag.tag_id)
        .where(CatalogImageTag.image_id.in_(ids))
    )
    for image_id, path, source in tags:
        states[image_id][TAGS].add((path, source))
    return states


def changes(
    before: Mapping[int, ImageState], after: Mapping[int, ImageState]
) -> dict[int, tuple[ImageState, ImageState]]:
    """Return, per image that changed, the changed fields before and after.

    Tag assignments removed by the change go into ``before["tags"]``, added ones into
    ``after["tags"]``, each as sorted ``[path, source]`` pairs.
    """
    result: dict[int, tuple[ImageState, ImageState]] = {}
    for image_id, old in before.items():
        new = after.get(image_id)
        if new is None:
            continue
        was: ImageState = {}
        now: ImageState = {}
        for name in FIELDS:
            if old[name] != new[name]:
                was[name], now[name] = old[name], new[name]
        if removed := old[TAGS] - new[TAGS]:
            was[TAGS] = sorted(list(t) for t in removed)
        if added := new[TAGS] - old[TAGS]:
            now[TAGS] = sorted(list(t) for t in added)
        if was or now:
            result[image_id] = (was, now)
    return result


def _stars(rating: int) -> str:
    return "★" * rating if rating else "keine Sterne"


def describe(action: str, diff: Mapping[int, tuple[ImageState, ImageState]]) -> str:
    """Return a short German text of what the change did (shown in the history)."""
    if action == ACTION_REMOVE:
        return "Aus dem Katalog entfernt"
    parts: list[str] = []
    afters = [now for _, now in diff.values()]
    ratings = {now["rating"] for now in afters if "rating" in now}
    if len(ratings) == 1:
        parts.append(f"Bewertung {_stars(next(iter(ratings)))}")
    elif ratings:
        parts.append("Bewertung")
    rejected = {now["rejected"] for now in afters if "rejected" in now}
    if rejected == {True}:
        parts.append("abgelehnt")
    elif rejected == {False}:
        parts.append("Ablehnung aufgehoben")
    elif rejected:
        parts.append("Abgelehnt")
    fields = {f for now in afters for f in now if f not in {"rating", "rejected", TAGS}}
    parts.extend(dict.fromkeys(_FIELD_NAMES[f] for f in FIELDS if f in fields))
    added = sorted({p for now in afters for p, _ in now.get(TAGS, [])})
    removed = sorted({p for was, _ in diff.values() for p, _ in was.get(TAGS, [])})
    if added:
        parts.append("Tags +" + ", +".join(added[:3]) + (" …" if len(added) > 3 else ""))
    if removed:
        parts.append("Tags −" + ", −".join(removed[:3]) + (" …" if len(removed) > 3 else ""))
    text_ = ", ".join(parts) or "Metadaten"
    return text_[0].upper() + text_[1:]


async def _entry(session: AsyncSession, action: str, label: str, group: str | None) -> int:
    """Return the entry of ``group`` (a later part of the same action) or a new one.

    Plain statements, no ORM objects: nothing is left in the session for a later flush.
    """
    if group:
        found = (
            await session.execute(
                select(CatalogUndo.id, CatalogUndo.action, CatalogUndo.undone_at)
                .where(CatalogUndo.undo_group == group)
                .with_for_update()
            )
        ).first()
        if found is not None and found.action == action and found.undone_at is None:
            return found.id
        if found is not None:  # a key used for something else: keep the entries apart
            group = None
    return (
        await session.execute(
            insert(CatalogUndo)
            .values(action=action, label=label, images=0, undo_group=group)
            .returning(CatalogUndo.id)
        )
    ).scalar_one()


async def _count(session: AsyncSession, undo_id: int) -> None:
    images = select(func.count()).where(CatalogUndoItem.undo_id == undo_id).scalar_subquery()
    await session.execute(
        update(CatalogUndo).where(CatalogUndo.id == undo_id).values(images=images)
    )


async def record_changes(
    session: AsyncSession,
    action: str,
    before: Mapping[int, ImageState],
    after: Mapping[int, ImageState],
    group: str | None = None,
) -> int | None:
    """Record an edit, tag change or paste; return the entry's id (``None``: no change).

    ``group`` names the action in the browser: its later parts join the same entry.
    """
    diff = changes(before, after)
    if not diff:
        return None
    undo_id = await _entry(session, action, describe(action, diff), group)
    await session.execute(
        pg_insert(CatalogUndoItem).on_conflict_do_nothing(),
        [
            {"undo_id": undo_id, "image_id": i, "before": was, "after": now}
            for i, (was, now) in diff.items()
        ],
    )
    await _count(session, undo_id)
    await _prune(session)
    return undo_id


# everything a removal takes along, in one statement on the server (a folder can hold
# tens of thousands of images)
_SNAPSHOT = text(
    "INSERT INTO catalog_undo_items (undo_id, image_id, before)"
    " SELECT :undo, c.id, jsonb_build_object("
    "  'row', to_jsonb(c),"
    "  'tags', (SELECT coalesce(jsonb_agg(jsonb_build_array(t.path, it.source)"
    "           ORDER BY t.path, it.source), '[]'::jsonb)"
    "           FROM catalog_image_tags it JOIN catalog_tags t ON t.id = it.tag_id"
    "           WHERE it.image_id = c.id),"
    "  'prompt', (SELECT p.prompt_id FROM prompt_images p WHERE p.image_id = c.id),"
    "  'variant', (SELECT v.group_id FROM catalog_variants v WHERE v.image_id = c.id),"
    "  'albums', (SELECT coalesce(jsonb_agg(jsonb_build_array(m.collection_id, m.pos)),"
    "            '[]'::jsonb) FROM catalog_collection_images m WHERE m.image_id = c.id),"
    "  'clip', (SELECT jsonb_build_object('embedding', e.embedding::text,"
    "           'model', e.model_name) FROM image_clip_embeddings e WHERE e.image_id = c.id))"
    " FROM catalog_images c WHERE c.id = ANY(:ids)"
    " ON CONFLICT DO NOTHING"
).bindparams(_IDS)


async def record_removal(
    session: AsyncSession, image_ids: Sequence[int], group: str | None = None
) -> int | None:
    """Keep what removing the images takes along (call before deleting them)."""
    ids = sorted(set(image_ids))
    if not ids:
        return None
    undo_id = await _entry(session, ACTION_REMOVE, describe(ACTION_REMOVE, {}), group)
    await session.execute(_SNAPSHOT, {"undo": undo_id, "ids": ids})
    await _count(session, undo_id)
    await _prune(session)
    return undo_id


async def _prune(session: AsyncSession) -> int:
    """Drop expired entries and those beyond the newest :data:`KEEP_ENTRIES`."""
    newest = select(CatalogUndo.id).order_by(CatalogUndo.id.desc()).limit(KEEP_ENTRIES)
    cutoff = datetime.now(UTC) - timedelta(days=KEEP_DAYS)
    result = await session.execute(
        delete(CatalogUndo).where(
            (CatalogUndo.created_at < cutoff) | CatalogUndo.id.not_in(newest.scalar_subquery())
        )
    )
    return affected_rows(result)


# --- history -----------------------------------------------------------------------------


async def history(session: AsyncSession, limit: int = 50) -> list[CatalogUndo]:
    """Return the newest entries, newest first."""
    stmt = select(CatalogUndo).order_by(CatalogUndo.id.desc()).limit(limit)
    return list(await session.scalars(stmt))


# --- taking back -------------------------------------------------------------------------


async def group_entry(session: AsyncSession, group: str) -> int:
    """Return the id of the entry of action key ``group``."""
    undo_id = await session.scalar(select(CatalogUndo.id).where(CatalogUndo.undo_group == group))
    if undo_id is None:
        raise UndoNotFoundError("nothing to take back for this action (no change, or expired)")
    return undo_id


async def undo(session: AsyncSession, undo_id: int) -> UndoResult:
    """Take entry ``undo_id`` back (caller commits).

    Raises :class:`UndoNotFoundError` for an unknown or expired entry and
    :class:`UndoError` for one taken back already.
    """
    entry = (
        await session.execute(
            select(CatalogUndo.action, CatalogUndo.undone_at)
            .where(CatalogUndo.id == undo_id)
            .with_for_update()
        )
    ).first()
    if entry is None:
        raise UndoNotFoundError(f"no undo entry {undo_id} (expired?)")
    if entry.undone_at is not None:
        raise UndoError("already taken back")
    if entry.action == ACTION_REMOVE:
        result = await _bring_back(session, undo_id)
    else:
        result = await _restore_changes(session, entry.action, undo_id)
    await session.execute(
        update(CatalogUndo)
        .where(CatalogUndo.id == undo_id)
        .values(
            undone_at=datetime.now(UTC),
            result={"restored": result.restored, "skipped": result.skipped},
        )
    )
    log.info(
        "undo %d (%s): %d restored, %d skipped",
        undo_id,
        entry.action,
        result.restored,
        result.skipped,
    )
    return result


async def _tag_ids(session: AsyncSession, paths: set[str]) -> dict[str, int]:
    """Return the ids of the tags, creating missing ones (deleted since)."""
    if not paths:
        return {}
    rows = await session.execute(
        select(CatalogTag.path, CatalogTag.id).where(CatalogTag.path.in_(paths))
    )
    found: dict[str, int] = {path: tag_id for path, tag_id in rows}
    if missing := sorted(paths - found.keys()):
        for path, tag in zip(missing, await ensure_tags(session, missing), strict=True):
            found[path] = tag.id
    return found


async def _restore_changes(session: AsyncSession, action: str, undo_id: int) -> UndoResult:
    rows = await session.execute(
        select(CatalogUndoItem.image_id, CatalogUndoItem.before, CatalogUndoItem.after)
        .where(CatalogUndoItem.undo_id == undo_id)
        .order_by(CatalogUndoItem.image_id)
    )
    items: list[tuple[int, ImageState, ImageState | None]] = [
        (image_id, was, now) for image_id, was, now in rows
    ]
    current = await capture(session, [i for i, _, _ in items])
    updates: dict[frozenset[str], list[dict[str, Any]]] = defaultdict(list)
    drop: list[tuple[int, str, str]] = []
    add: list[tuple[int, str, str]] = []
    restored = skipped = 0
    for image_id, was, now in items:
        state = current.get(image_id)
        now = now or {}
        if state is None:  # removed from the catalog since
            skipped += 1
            continue
        values: dict[str, Any] = {}
        conflict = False
        for name in FIELDS:
            if name not in now:
                continue
            if state[name] == now[name]:
                values[name] = was[name]
            else:
                conflict = True
        if conflict and any(name in now for name in LOCATION_FIELDS):
            moved = any(name in now and state[name] != now[name] for name in LOCATION_FIELDS)
            if moved:  # a position changed since stays whole
                values = {k: v for k, v in values.items() if k not in LOCATION_FIELDS}
        if values:
            updates[frozenset(values)].append({"id": image_id, **values})
        drop.extend(
            (image_id, path, source)
            for path, source in now.get(TAGS, [])
            if (path, source) in state[TAGS]
        )
        assigned = {path for path, _ in state[TAGS]}
        add.extend(
            (image_id, path, source) for path, source in was.get(TAGS, []) if path not in assigned
        )
        if conflict:
            skipped += 1
        else:
            restored += 1
    for rows in updates.values():
        await session.execute(update(CatalogImage), rows)
    tag_ids = await _tag_ids(session, {path for _, path, _ in drop + add})
    if drop:
        await session.execute(
            delete(CatalogImageTag).where(
                tuple_(
                    CatalogImageTag.image_id, CatalogImageTag.tag_id, CatalogImageTag.source
                ).in_([(i, tag_ids[p], s) for i, p, s in drop])
            )
        )
    if add:
        stmt = insert(CatalogImageTag)
        await session.execute(
            stmt,
            [{"image_id": i, "tag_id": tag_ids[p], "source": s} for i, p, s in add],
        )
    return UndoResult(action, restored, skipped, [i for i, _, _ in items if i in current])


# a removed image comes back unless its id or path is in the catalog again; a series
# dissolved since is not brought back
_BRING_BACK = text(
    "INSERT INTO catalog_images"
    " SELECT (jsonb_populate_record(NULL::catalog_images, i.before->'row'"
    "   || CASE WHEN EXISTS (SELECT 1 FROM catalog_series s"
    "            WHERE s.id = (i.before->'row'->>'series_id')::int)"
    "      THEN '{}'::jsonb ELSE '{\"series_id\": null, \"series_pos\": null}'::jsonb END)).*"
    " FROM catalog_undo_items i"
    " WHERE i.undo_id = :undo AND NOT EXISTS (SELECT 1 FROM catalog_images c"
    "   WHERE c.id = i.image_id OR c.path = i.before->'row'->>'path')"
    " ORDER BY i.image_id"
    " RETURNING id"
)
_TAG_PATHS = text(
    "SELECT DISTINCT e->>0 FROM catalog_undo_items i,"
    " jsonb_array_elements(i.before->'tags') e"
    " WHERE i.undo_id = :undo AND i.image_id = ANY(:ids)"
).bindparams(_IDS)
_BRING_BACK_TAGS = text(
    "INSERT INTO catalog_image_tags (image_id, tag_id, source)"
    " SELECT i.image_id, t.id, e->>1 FROM catalog_undo_items i"
    " CROSS JOIN LATERAL jsonb_array_elements(i.before->'tags') e"
    " JOIN catalog_tags t ON t.path = e->>0"
    " WHERE i.undo_id = :undo AND i.image_id = ANY(:ids)"
    " ON CONFLICT DO NOTHING"
).bindparams(_IDS)
_BRING_BACK_PROMPTS = text(
    "INSERT INTO prompt_images (image_id, prompt_id)"
    " SELECT i.image_id, (i.before->>'prompt')::int FROM catalog_undo_items i"
    " WHERE i.undo_id = :undo AND i.image_id = ANY(:ids)"
    " AND i.before->>'prompt' IS NOT NULL"
    " AND EXISTS (SELECT 1 FROM prompts p WHERE p.id = (i.before->>'prompt')::int)"
    " ON CONFLICT DO NOTHING"
).bindparams(_IDS)
_BRING_BACK_VARIANTS = text(
    "INSERT INTO catalog_variants (image_id, group_id)"
    " SELECT i.image_id, (i.before->>'variant')::int FROM catalog_undo_items i"
    " WHERE i.undo_id = :undo AND i.image_id = ANY(:ids)"
    " AND i.before->>'variant' IS NOT NULL"
    " ON CONFLICT DO NOTHING"
).bindparams(_IDS)
# to the same place, unless the album was deleted (entries of older versions lack 'albums')
_BRING_BACK_ALBUMS = text(
    "INSERT INTO catalog_collection_images (collection_id, image_id, pos)"
    " SELECT a.id, i.image_id, (e->>1)::int FROM catalog_undo_items i"
    " CROSS JOIN LATERAL jsonb_array_elements(i.before->'albums') e"
    " JOIN catalog_collections a ON a.id = (e->>0)::int"
    " WHERE i.undo_id = :undo AND i.image_id = ANY(:ids)"
    " ON CONFLICT DO NOTHING"
).bindparams(_IDS)
_BRING_BACK_CLIP = text(
    "INSERT INTO image_clip_embeddings (image_id, embedding, model_name)"
    " SELECT i.image_id, (i.before->'clip'->>'embedding')::halfvec,"
    " i.before->'clip'->>'model' FROM catalog_undo_items i"
    " WHERE i.undo_id = :undo AND i.image_id = ANY(:ids)"
    " AND i.before->'clip'->>'embedding' IS NOT NULL"
    " ON CONFLICT DO NOTHING"
).bindparams(_IDS)
# the folder watch and a repeated Darktable import may take them again
_FORGET_REMOVAL = (
    text(
        "DELETE FROM catalog_removed_files r USING catalog_images c"
        " WHERE c.id = ANY(:ids) AND r.path IN (c.path, c.companion_path)"
    ).bindparams(_IDS),
    text(
        "DELETE FROM catalog_removed r USING catalog_images c"
        " WHERE c.id = ANY(:ids) AND r.darktable_id = c.darktable_id"
    ).bindparams(_IDS),
)


async def _bring_back(session: AsyncSession, undo_id: int) -> UndoResult:
    total = (
        await session.scalar(select(func.count()).where(CatalogUndoItem.undo_id == undo_id)) or 0
    )
    ids = sorted((await session.execute(_BRING_BACK, {"undo": undo_id})).scalars())
    if ids:
        params = {"undo": undo_id, "ids": ids}
        paths = set((await session.execute(_TAG_PATHS, params)).scalars())
        await _tag_ids(session, paths)  # tags deleted since are created again
        for stmt in (
            _BRING_BACK_TAGS,
            _BRING_BACK_PROMPTS,
            _BRING_BACK_VARIANTS,
            _BRING_BACK_ALBUMS,
            _BRING_BACK_CLIP,
            *_FORGET_REMOVAL,
        ):
            await session.execute(stmt, params)
        await prune_series(session)
    return UndoResult(ACTION_REMOVE, len(ids), total - len(ids), ids)
