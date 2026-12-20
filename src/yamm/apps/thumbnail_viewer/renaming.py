"""Rename catalog files to one scheme of names (``specs/umbenennen.md``).

:func:`plan_rename` works out the new names of the catalog images in a folder (with or
without its sub-folders) or of a selection, without changing anything: the rules of
:mod:`.naming`, the artist of the folder from the name rules, the series and persons of
an image where nothing else is left, and a counter ``-001`` where several files of a
folder would be called the same. Files of one old stem (``a.jpg`` and ``a.png``) are one
*unit*: they keep one stem, since they share their sidecars.

:func:`run_rename` carries a plan out folder by folder: every file goes to a temporary
name first (``.yamm-rename-…``, skipped by imports), then to its new one, so swapped names
and changes of case only work on NTFS too; then the catalog follows in one transaction
(:func:`~.relocate.relocate_files`) and the old names are kept (``catalog_renames``). If a
step or the catalog fails, the folder is renamed back. :func:`revert_run` takes a run back.
"""

import asyncio
import os
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

from sqlalchemy import ColumnElement, Select, delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import aliased

from yamm.apps.name_tagger.matching import NameKind, folder_words
from yamm.apps.name_tagger.models import CatalogName
from yamm.apps.name_tagger.names import APPROVED, load_rules
from yamm.apps.thumbnail_viewer import naming
from yamm.apps.thumbnail_viewer.models import (
    MEDIA_VIDEO,
    CatalogImage,
    CatalogImageTag,
    CatalogRename,
    CatalogRenameRun,
)
from yamm.apps.thumbnail_viewer.moving import MoveError, undo
from yamm.apps.thumbnail_viewer.relocate import relocate_files
from yamm.apps.thumbnail_viewer.removal import STEM_SIDECARS
from yamm.shared.files import RENAME_PREFIX, is_media
from yamm.shared.logging import get_logger

log = get_logger(__name__)

#: why a file cannot be renamed, as the preview shows it
MISSING = "missing"
TAKEN = "taken"
INVALID = "invalid"
SAME_SUFFIX = "same_suffix"

_MAX_NAME = 200
_CHUNK = 5000


class RenameError(ValueError):
    """The request cannot be planned (nothing to rename, a bad name given by hand, ...)."""


@dataclass(frozen=True, slots=True)
class RenameOptions:
    """The switches of the preview (§ 3.2) and what the user changed in it."""

    drop_post_ids: bool = True
    drop_hashes: bool = True
    #: image id → stem given by hand
    overrides: Mapping[int, str] = field(default_factory=dict)
    #: images left as they are
    exclude: frozenset[int] = frozenset()


@dataclass(slots=True)
class Row:
    """A catalog image in the preview: its old and new name."""

    image_id: int
    folder: str
    old: str
    new: str
    reasons: list[str] = field(default_factory=list)
    problem: str | None = None
    excluded: bool = False

    @property
    def changes(self) -> bool:
        """Whether the file gets another name."""
        return self.new != self.old and self.problem is None and not self.excluded


@dataclass(slots=True)
class FolderPlan:
    """The renames of one folder."""

    folder: Path
    rows: list[Row]
    #: ``(old, new)`` of every file that changes, images and sidecars
    steps: list[tuple[Path, Path]] = field(default_factory=list)
    #: catalog image id of an old path among the steps
    images: dict[Path, int] = field(default_factory=dict)


@dataclass(slots=True)
class RenamePlan:
    """The renames of all folders."""

    label: str
    folders: list[FolderPlan]

    @property
    def rows(self) -> list[Row]:
        """The preview rows, folder by folder."""
        return [row for f in self.folders for row in f.rows]

    @property
    def files(self) -> int:
        """Files renamed (images, variants and sidecars)."""
        return sum(len(f.steps) for f in self.folders)


@dataclass(slots=True)
class RenameProgress:
    """Folders renamed so far."""

    total: int = 0
    done: int = 0
    images: int = 0
    files: int = 0
    run_id: int | None = None
    failed: list[str] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class FolderImage:
    """A catalog image of a folder to plan: ``selected`` ones are renamed, the rest stay."""

    id: int
    path: Path
    taken_at: datetime | None
    video: bool
    missing: bool
    selected: bool


def valid_stem(stem: str) -> bool:
    """Whether ``stem`` can be a file name given by hand."""
    return (
        bool(stem)
        and stem == stem.strip()
        and not stem.startswith(".")
        and not stem.endswith(".")
        and "/" not in stem
        and "\\" not in stem
        and "\0" not in stem
        and len(stem) <= _MAX_NAME
    )


def _first(name: str) -> str:
    """Return the part of a file name before its first dot, ignoring case (a stem it blocks)."""
    return name.split(".", 1)[0].casefold()


def _listing(folder: Path) -> tuple[dict[str, Path], set[str]]:
    """Files of ``folder`` by their name ignoring case, and its sub-folder names."""
    files: dict[str, Path] = {}
    dirs: set[str] = set()
    with os.scandir(folder) as entries:
        for entry in entries:
            if entry.is_dir(follow_symlinks=False):
                dirs.add(entry.name.casefold())
            elif entry.is_file():
                files[entry.name.casefold()] = Path(entry.path)
    return files, dirs


def _sidecars(member: Path, files: Mapping[str, Path]) -> list[Path]:
    names = [f"{member.name}.xmp", f"{member.name}.json"]
    names += [f"{member.stem}{suffix}" for suffix in STEM_SIDECARS]
    found = (files.get(n.casefold()) for n in names)
    return [p for p in found if p is not None and not is_media(p, raw=True)]


def plan_folder(
    folder: Path,
    images: Sequence[FolderImage],
    options: RenameOptions,
    artists: Sequence[Sequence[str]],
    tags: Mapping[int, list[str]],
) -> FolderPlan:
    """Plan the renames of ``folder`` (blocking): the rules, then the counters."""
    files, dirs = _listing(folder)
    by_path = {i.path: i for i in images}
    plan = FolderPlan(folder, [])
    for image in images:
        # the disk decides: a file marked missing but found again is renamed (and found)
        if image.selected and image.path.name.casefold() not in files:
            name = image.path.name
            plan.rows.append(Row(image.id, str(folder), name, name, problem=MISSING))

    stems: dict[str, list[Path]] = defaultdict(list)
    for path in files.values():
        if is_media(path, raw=True):
            stems[path.stem.casefold()].append(path)
    units: list[naming.Unit] = []
    unit_rows: dict[int, list[Row]] = {}
    members_of: dict[int, list[Path]] = {}
    images_of: dict[int, list[FolderImage]] = {}
    moving: set[Path] = set()
    for members in stems.values():
        members.sort(key=lambda p: p.name)
        known = [by_path[p] for p in members if p in by_path]
        if not any(i.selected for i in known):
            continue
        rows = [Row(i.id, str(folder), i.path.name, i.path.name) for i in known]
        if any(i.id in options.exclude for i in known):
            for row in rows:
                row.excluded = True
            plan.rows += rows
            continue
        old = members[0].stem
        given = next((options.overrides[i.id] for i in known if i.id in options.overrides), None)
        if given is not None and not valid_stem(given):
            for row in rows:
                row.problem = INVALID
            plan.rows += rows
            continue
        cleaned = naming.clean(
            old,
            artists=artists,
            drop_post_ids=options.drop_post_ids,
            drop_hashes=options.drop_hashes,
        )
        stem, reasons = cleaned.stem, set(cleaned.reasons)
        if not stem or naming.numbers_only(stem):
            # numbers only (pages, frames): the folder's name, so the pages of a folder
            # share one name and their counter follows the old order (no tags: they differ)
            found = [] if stem else [w for i in known for w in tags.get(i.id, [])]
            stem, why = naming.fallback(
                list(dict.fromkeys(found)), folder.name, all(i.video for i in known)
            )
            reasons.add(why)
        unit = naming.Unit(
            old=old,
            stem=stem,
            settled=None
            if given is not None
            else naming.settled(
                old,
                [p.suffix[1:] for p in members],
                artists=artists,
                drop_post_ids=options.drop_post_ids,
                drop_hashes=options.drop_hashes,
            ),
            fixed=given,
            order=(
                naming.natural_key(old),
                min((i.taken_at or datetime.max for i in known), default=datetime.max),
                min((i.id for i in known), default=0),
            ),
        )
        index = len(units)
        units.append(unit)
        members_of[index] = members
        images_of[index] = known
        moving.update(members)
        for member in members:
            moving.update(_sidecars(member, files))
        for row in rows:
            row.reasons = sorted(reasons) if unit.settled is None else []
        plan.rows += rows
        unit_rows[index] = rows

    blocked = {_first(p.name) for p in files.values() if p not in moving}
    blocked |= {p.stem.casefold() for p in files.values() if p not in moving}
    blocked |= dirs
    problems = set(naming.number(units, blocked))
    for index, unit in enumerate(units):
        rows = unit_rows[index]
        if unit.old in problems:
            for row in rows:
                row.problem = TAKEN
            continue
        if unit.numbered:
            for row in rows:
                row.reasons = sorted({*row.reasons, naming.NUMBER})
        if unit.fixed is not None:
            for row in rows:
                row.reasons = ["manual"]
        new_names: dict[Path, str] = {}
        used: set[str] = set()
        clash = False
        # a file whose suffix is in the scheme already keeps it (a.jpg before a.jpeg)
        for member in sorted(
            members_of[index],
            key=lambda p: (naming.extension(p.suffix[1:]) != p.suffix[1:], p.name),
        ):
            name = f"{unit.final}.{naming.extension(member.suffix[1:])}"
            if name.casefold() in used:
                name = f"{unit.final}.{member.suffix[1:].lower()}"
            if name.casefold() in used:
                clash = True
            used.add(name.casefold())
            new_names[member] = name
        if clash:
            for row in rows:
                row.problem = SAME_SUFFIX
            continue
        ids = {i.path: i.id for i in images_of[index]}
        for row in rows:
            path = next(p for p, i in ids.items() if i == row.image_id)
            row.new = new_names[path]
            if row.new != row.old and naming.FORM not in row.reasons and not row.reasons:
                row.reasons = [naming.FORM]
        done: set[Path] = set()
        for member, name in new_names.items():
            if name != member.name:
                plan.steps.append((member, folder / name))
                if member in ids:
                    plan.images[member] = ids[member]
            for sidecar in _sidecars(member, files):
                if sidecar in done:
                    continue
                done.add(sidecar)
                target = naming.sidecar_name(sidecar.name, member.name, name, unit.old, unit.final)
                if target != sidecar.name:
                    plan.steps.append((sidecar, folder / target))
    return plan


async def _artists(session: AsyncSession) -> list[tuple[str, int]]:
    """Return the folders of the name rules and the level that names the artist."""
    found = []
    for rule in await load_rules(session):
        for index, level in enumerate(rule.levels):
            if level is NameKind.ARTIST:
                found.append((rule.dir, index))
    return found


def _artist_words(folder: str, rules: Sequence[tuple[str, int]]) -> list[list[str]]:
    """Return the artist names (as words) the folder rules give ``folder``."""
    best = max(
        (r for r in rules if folder.startswith(f"{r[0]}/")), key=lambda r: len(r[0]), default=None
    )
    if best is None:
        return []
    parts = folder[len(best[0]) + 1 :].split("/")
    if best[1] >= len(parts):
        return []
    return [w for name in folder_words(parts[best[1]]) if (w := naming.words(name))]


async def _tag_words(session: AsyncSession, ids: Sequence[int]) -> dict[int, list[str]]:
    """Return the words of the approved series and persons each image is tagged with.

    A person brings its series along (its tag stands for both).
    """
    series = aliased(CatalogName)
    names = {
        tag_id: (kind, label, series_label)
        for tag_id, kind, label, series_label in await session.execute(
            select(CatalogName.tag_id, CatalogName.kind, CatalogName.label, series.label)
            .outerjoin(series, series.id == CatalogName.series_id)
            .where(
                CatalogName.state == APPROVED,
                CatalogName.tag_id.is_not(None),
                CatalogName.kind.in_([NameKind.SERIES.value, NameKind.CHARACTER.value]),
            )
        )
    }
    if not names:
        return {}
    by_image: dict[int, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
    for start in range(0, len(ids), _CHUNK):
        chunk = ids[start : start + _CHUNK]
        rows = await session.execute(
            select(CatalogImageTag.image_id, CatalogImageTag.tag_id).where(
                CatalogImageTag.image_id.in_(chunk), CatalogImageTag.tag_id.in_(list(names))
            )
        )
        for image_id, tag_id in rows:
            kind, label, series_label = names[tag_id]
            found = by_image[image_id]
            if label not in found[kind]:
                found[kind].append(label)
            # None without a series (outer join), whatever the column type says
            if series_label and series_label not in found[NameKind.SERIES.value]:
                found[NameKind.SERIES.value].append(series_label)
    return {i: naming.tag_words(t) for i, t in by_image.items()}


def _in_dir(directory: str, recursive: bool) -> ColumnElement[bool]:
    if recursive:
        return or_(
            CatalogImage.folder == directory,
            CatalogImage.folder.startswith(f"{directory}/", autoescape=True),
        )
    return CatalogImage.folder == directory


def _image_query() -> Select[int, str, str, datetime | None, str, bool]:
    return select(
        CatalogImage.id,
        CatalogImage.path,
        CatalogImage.folder,
        CatalogImage.taken_at,
        CatalogImage.media_type,
        CatalogImage.missing,
    )


async def plan_rename(
    session: AsyncSession,
    *,
    directory: Path | None = None,
    recursive: bool = False,
    image_ids: Sequence[int] = (),
    options: RenameOptions | None = None,
) -> RenamePlan:
    """Plan renaming the images of ``directory`` or the selected ``image_ids``.

    Nothing changes. All catalog images of the folders involved are read: the ones not
    selected keep their names and count as taken.
    """
    options = options or RenameOptions()
    if directory is not None:
        selected = set(
            await session.scalars(select(CatalogImage.id).where(_in_dir(str(directory), recursive)))
        )
        label = str(directory)
    else:
        selected = set()
        for start in range(0, len(image_ids), _CHUNK):
            selected |= set(
                await session.scalars(
                    select(CatalogImage.id).where(
                        CatalogImage.id.in_(image_ids[start : start + _CHUNK])
                    )
                )
            )
        label = f"Auswahl ({len(selected)})"
    if not selected:
        raise RenameError("no catalog images to rename")
    folders: set[str] = set()
    ids = sorted(selected)
    for start in range(0, len(ids), _CHUNK):
        folders |= set(
            await session.scalars(
                select(CatalogImage.folder)
                .where(CatalogImage.id.in_(ids[start : start + _CHUNK]))
                .distinct()
            )
        )
    images: dict[str, list[FolderImage]] = defaultdict(list)
    ordered = sorted(folders)
    for start in range(0, len(ordered), 500):
        rows = await session.execute(
            _image_query().where(CatalogImage.folder.in_(ordered[start : start + 500]))
        )
        for image_id, path, folder, taken_at, media_type, missing in rows:
            images[folder].append(
                FolderImage(
                    image_id,
                    Path(path),
                    taken_at,
                    media_type == MEDIA_VIDEO,
                    missing,
                    image_id in selected,
                )
            )
    rules = await _artists(session)
    tags = await _tag_words(session, ids)

    def work() -> list[FolderPlan]:
        plans = []
        for folder in ordered:
            path = Path(folder)
            if not path.is_dir():
                plans.append(
                    FolderPlan(
                        path,
                        [
                            Row(i.id, folder, i.path.name, i.path.name, problem=MISSING)
                            for i in images[folder]
                            if i.selected
                        ],
                    )
                )
                continue
            plans.append(
                plan_folder(path, images[folder], options, _artist_words(folder, rules), tags)
            )
        return plans

    return RenamePlan(label, await asyncio.to_thread(work))


def _temporary(index: int, path: Path) -> Path:
    return path.with_name(f"{RENAME_PREFIX}{index}-{path.name}")


def rename_on_disk(steps: Sequence[tuple[Path, Path]]) -> list[tuple[Path, Path]]:
    """Rename ``(old, new)`` in two phases (blocking); return the steps done as one list.

    A failure renames the files back before the error is raised.
    """
    done: list[tuple[Path, Path]] = []
    try:
        temporary = []
        for index, (old, new) in enumerate(steps):
            between = _temporary(index, old)
            if between.exists():
                raise MoveError(f"{between} exists already")
            os.rename(old, between)
            done.append((old, between))
            temporary.append((between, new))
        for between, new in temporary:
            if new.exists():
                raise MoveError(f"{new} exists already")
            os.rename(between, new)
            done.append((between, new))
    except BaseException:
        undo(done)
        raise
    return [(old, new) for old, new in steps]


async def _apply(
    factory: async_sessionmaker[AsyncSession],
    steps: Sequence[tuple[Path, Path]],
    record: Iterable[CatalogRename] = (),
) -> None:
    """Rename on disk, then in the catalog; the disk goes back if the catalog refuses."""
    done = await asyncio.to_thread(rename_on_disk, steps)
    media = [(str(a), str(b)) for a, b in done if is_media(a, raw=True)]
    sidecars = [(str(a), str(b)) for a, b in done if not is_media(a, raw=True)]
    try:
        async with factory() as session:
            await relocate_files(session, media, sidecars)
            # moving keeps names; here the stored file name changes with the path
            await session.execute(
                update(CatalogImage)
                .where(CatalogImage.path.in_([b for _, b in media]))
                .values(filename=func.regexp_replace(CatalogImage.path, "^.*/", ""))
                .execution_options(synchronize_session=False)
            )
            session.add_all(record)
            await session.commit()
    except BaseException:
        await asyncio.to_thread(rename_on_disk, [(b, a) for a, b in done])
        raise


async def run_rename(
    factory: async_sessionmaker[AsyncSession],
    plan: RenamePlan,
    progress: RenameProgress | None = None,
) -> RenameProgress:
    """Carry out ``plan`` folder by folder; a failed folder is renamed back and skipped."""
    progress = progress or RenameProgress()
    folders = [f for f in plan.folders if f.steps]
    progress.total = len(folders)
    if not folders:
        return progress
    async with factory() as session:
        run = CatalogRenameRun(label=plan.label, images=0, files=0)
        session.add(run)
        await session.commit()
        progress.run_id = run.id
    for folder in folders:
        record = [
            CatalogRename(
                run_id=progress.run_id,
                image_id=folder.images.get(old),
                old_path=str(old),
                new_path=str(new),
            )
            for old, new in folder.steps
        ]
        try:
            await _apply(factory, folder.steps, record)
        except (OSError, MoveError, ValueError) as exc:
            log.warning("renaming in %s failed: %s", folder.folder, exc)
            progress.failed.append(f"{folder.folder}: {exc}")
        else:
            progress.images += len(folder.images)
            progress.files += len(folder.steps)
        progress.done += 1
    async with factory() as session:
        run = await session.get(CatalogRenameRun, progress.run_id)
        assert run is not None
        if progress.files == 0:
            await session.delete(run)
            progress.run_id = None
        else:
            run.images, run.files = progress.images, progress.files
        await session.commit()
    log.info(
        "renamed %d files (%d images) in %d folders", progress.files, progress.images, progress.done
    )
    return progress


def _free(old: Path, new: Path) -> bool:
    """Whether ``old`` is free to rename ``new`` back to (or only differs from it in case)."""
    if not old.exists():
        return True
    try:
        return os.path.samefile(old, new)
    except OSError:
        return False


async def revert_run(factory: async_sessionmaker[AsyncSession], run_id: int) -> dict[str, object]:
    """Rename the files of a run back where they still have their new name.

    Files whose new name is gone or whose old name is taken are listed as skipped.
    """
    async with factory() as session:
        run = await session.get(CatalogRenameRun, run_id)
        if run is None:
            raise RenameError(f"no rename run {run_id}")
        if run.reverted_at is not None:
            raise RenameError("this run was taken back already")
        rows = list(
            await session.scalars(select(CatalogRename).where(CatalogRename.run_id == run_id))
        )

    def check() -> tuple[dict[str, list[CatalogRename]], list[str]]:
        folders: dict[str, list[CatalogRename]] = defaultdict(list)
        skipped = []
        for row in rows:
            old, new = Path(row.old_path), Path(row.new_path)
            if new.is_file() and _free(old, new):
                folders[str(PurePosixPath(row.new_path).parent)].append(row)
            else:
                skipped.append(row.old_path)
        return folders, skipped

    folders, skipped = await asyncio.to_thread(check)
    restored = 0
    for folder, items in sorted(folders.items()):
        steps = [(Path(r.new_path), Path(r.old_path)) for r in items]
        try:
            await _apply(factory, steps)
        except (OSError, MoveError, ValueError) as exc:
            log.warning("taking back the renames in %s failed: %s", folder, exc)
            skipped += [r.old_path for r in items]
            continue
        restored += len(items)
        async with factory() as session:
            await session.execute(
                delete(CatalogRename).where(CatalogRename.id.in_([r.id for r in items]))
            )
            await session.commit()
    result: dict[str, object] = {"restored": restored, "skipped": skipped}
    async with factory() as session:
        run = await session.get(CatalogRenameRun, run_id)
        assert run is not None
        run.reverted_at = datetime.now(UTC)
        run.result = result
        await session.commit()
    return result


async def old_names(session: AsyncSession, image_ids: Sequence[int]) -> dict[int, str]:
    """Return the first old file name of each image renamed by a run still standing."""
    rows = await session.execute(
        select(CatalogRename.image_id, CatalogRename.old_path)
        .join(CatalogRenameRun, CatalogRenameRun.id == CatalogRename.run_id)
        .where(CatalogRename.image_id.in_(image_ids))
        .order_by(CatalogRename.id)
    )
    found: dict[int, str] = {}
    for image_id, old in rows:
        if image_id is not None:
            found.setdefault(image_id, PurePosixPath(old).name)
    return found
