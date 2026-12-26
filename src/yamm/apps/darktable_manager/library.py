"""Strictly read-only access to Darktable's ``library.db`` and ``data.db``.

Darktable may be running while we read, so :func:`snapshot` first copies both databases
via SQLite's online backup API from a ``mode=ro`` connection. :class:`DarktableLibrary`
then opens the private copies with ``immutable=1``: SQLite neither locks nor writes them.
Nothing in this module ever opens a Darktable database writable.
"""

import shutil
import sqlite3
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from types import TracebackType
from typing import Self

from yamm.apps.darktable_manager import queries
from yamm.apps.darktable_manager.models import (
    CameraData,
    ColorLabel,
    DtImage,
    DtTag,
    FilmRoll,
    ImageTag,
    TextMetadata,
)
from yamm.apps.darktable_manager.paths import PathMap, to_local
from yamm.apps.darktable_manager.tags import is_internal
from yamm.shared.files import ensure_dir
from yamm.shared.geo import point_or_none
from yamm.shared.logging import get_logger
from yamm.shared.media import in_container

log = get_logger(__name__)

RATING_MASK = 0x7
LEGACY_REJECTED = 6
REJECTED_FLAG = 0x8
_GTIMESPAN_EPOCH = datetime(1, 1, 1)
_UNIX_SECONDS_LIMIT = 10**11  # anything larger is a GTimeSpan, not unix seconds
#: share of tag assignments without a tag in data.db from which both do not belong together
MISMATCH_SHARE = 0.1


class DarktableError(RuntimeError):
    """Raised when a Darktable database is missing or unreadable."""


@dataclass(frozen=True, slots=True)
class DarktableFiles:
    """Locations of the two Darktable databases."""

    library: Path
    data: Path

    def check(self) -> None:
        """Raise :class:`DarktableError` unless both files exist."""
        for path in (self.library, self.data):
            if not path.is_file():
                hint = ""
                if in_container():
                    hint = (
                        " (inside the container: mount its folder read-only in "
                        "docker-compose.override.yml)"
                    )
                raise DarktableError(f"Darktable database not found: {path}{hint}")


def _uri(path: Path, *, immutable: bool) -> str:
    """Build a read-only SQLite URI for ``path``."""
    flag = "immutable=1" if immutable else "mode=ro"
    return f"{path.absolute().as_uri()}?{flag}"


def _backup(source: Path, target: Path) -> None:
    """Copy a (possibly live) database consistently without writing to it."""
    tmp = target.with_suffix(".tmp")
    tmp.unlink(missing_ok=True)
    with sqlite3.connect(_uri(source, immutable=False), uri=True) as src:
        dst = sqlite3.connect(tmp)
        try:
            src.backup(dst)
        finally:
            dst.close()
    shutil.move(tmp, target)


def snapshot(files: DarktableFiles, target_dir: Path) -> DarktableFiles:
    """Copy both databases into ``target_dir`` and return the copies' locations.

    The copies keep the source file names (e.g. ``library-privat.db``), so snapshots of
    different libraries do not overwrite each other.
    """
    files.check()
    if files.library.name == files.data.name:
        raise DarktableError(f"library and data database share the name {files.library.name!r}")
    ensure_dir(target_dir)
    copies = DarktableFiles(target_dir / files.library.name, target_dir / files.data.name)
    _backup(files.library, copies.library)
    _backup(files.data, copies.data)
    log.info("darktable snapshot written to %s", target_dir)
    return copies


def decode_timestamp(value: int | None) -> datetime | None:
    """Convert Darktable timestamps (GTimeSpan µs since year 1, or unix seconds)."""
    if value is None or value <= 0:
        return None
    if value < _UNIX_SECONDS_LIMIT:
        return datetime.fromtimestamp(value)
    return _GTIMESPAN_EPOCH + timedelta(microseconds=value)


def decode_rating(flags: int | None) -> tuple[int, bool]:
    """Return ``(stars 0-5, rejected)`` from ``images.flags``."""
    flags = flags or 0
    stars = flags & RATING_MASK
    rejected = bool(flags & REJECTED_FLAG) or stars == LEGACY_REJECTED
    return (0 if stars > 5 else stars), rejected


def _text(value: object) -> str | None:
    """Return a stripped text; empty values become ``None``."""
    text = str(value).strip() if value is not None else ""
    return text or None


def _colors(value: str | None) -> tuple[ColorLabel, ...]:
    if not value:
        return ()
    return tuple(sorted(ColorLabel(int(c)) for c in value.split(",") if int(c) in ColorLabel))


class DarktableLibrary:
    """Read-only view on a pair of Darktable databases (use as a context manager).

    Open it on a :func:`snapshot`; opening live databases directly works too, but then
    ``immutable=False`` must be passed so SQLite honours concurrent changes. Image and
    folder paths are translated with ``path_map`` (see :func:`~.paths.to_local`).
    """

    def __init__(
        self, files: DarktableFiles, *, immutable: bool = True, path_map: PathMap = ()
    ) -> None:
        """Open ``library.db`` read-only and attach ``data.db`` as schema ``data``."""
        files.check()
        self.files = files
        self.path_map = path_map
        self._conn = sqlite3.connect(_uri(files.library, immutable=immutable), uri=True)
        self._conn.execute("ATTACH DATABASE ? AS data", (_uri(files.data, immutable=immutable),))
        # Belt and braces on top of the read-only URIs: reject any write statement.
        self._conn.execute("PRAGMA query_only = ON")

    def __enter__(self) -> Self:
        """Return the open library."""
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        """Close the connection."""
        self.close()

    def close(self) -> None:
        """Close the SQLite connection."""
        self._conn.close()

    def schema_version(self) -> int:
        """Return Darktable's library schema version (``db_info``)."""
        row = self._conn.execute(queries.SCHEMA_VERSION).fetchone()
        return int(row[0]) if row else 0

    def film_rolls(self) -> list[FilmRoll]:
        """Return all imported folders."""
        return [
            FilmRoll(id=fid, folder=folder, local_folder=to_local(folder, self.path_map))
            for fid, folder in self._conn.execute(queries.FILM_ROLLS)
        ]

    def iter_images(self) -> Iterator[DtImage]:
        """Yield all images with decoded rating, timestamps and color labels."""
        for row in self._conn.execute(queries.IMAGES):
            (iid, film_id, filename, version, folder, width, height,
             taken, imported, changed, flags, colors,
             maker, model, lens, exposure, aperture, iso, focal, group,
             latitude, longitude, altitude) = row[:23]  # fmt: skip
            texts = dict(zip(queries.META_KEYS, row[23:], strict=True))
            stars, rejected = decode_rating(flags)
            separator = "\\" if "\\" in folder else "/"
            source = f"{folder.rstrip(separator)}{separator}{filename}"
            yield DtImage(
                id=iid,
                film_id=film_id,
                filename=filename,
                version=version or 0,
                source_path=source,
                local_path=to_local(source, self.path_map),
                width=width or None,
                height=height or None,
                taken_at=decode_timestamp(taken),
                imported_at=decode_timestamp(imported),
                changed_at=decode_timestamp(changed),
                rating=stars,
                rejected=rejected,
                color_labels=_colors(colors),
                camera=CameraData(
                    maker=_text(maker),
                    model=_text(model),
                    lens=_text(lens),
                    # stored as 32-bit floats (6.300000190734863)
                    exposure_time=round(exposure, 6) if exposure else None,
                    aperture=round(aperture, 2) if aperture else None,
                    iso=round(iso) if iso else None,
                    focal_length=round(focal, 1) if focal else None,
                ),
                texts=TextMetadata(**{k: _text(v) for k, v in texts.items()}),
                group_id=group if group and group != iid else None,
                # NULL or NaN when the image has no geotag
                location=point_or_none(latitude, longitude, altitude),
            )

    def tags(self, *, include_internal: bool = False) -> list[DtTag]:
        """Return the stored tags (without Darktable's automatic ones by default)."""
        return [
            DtTag(
                id=tid,
                path=name,
                synonyms=tuple(s.strip() for s in (synonyms or "").split(",") if s.strip()),
            )
            for tid, name, synonyms in self._conn.execute(queries.TAGS)
            if include_internal or not is_internal(name)
        ]

    def iter_image_tags(self) -> Iterator[ImageTag]:
        """Yield all tag assignments (including internal tags; filter by tag id)."""
        for image_id, tag_id in self._conn.execute(queries.IMAGE_TAGS):
            yield ImageTag(image_id, tag_id)

    def tag_link_pairing(self) -> tuple[int, int]:
        """Return ``(tag assignments, those whose tag id is missing in data.db)``."""
        total, unknown = self._conn.execute(queries.TAG_LINK_PAIRING).fetchone()
        return int(total), int(unknown)

    def check_pairing(self) -> None:
        """Raise :class:`DarktableError` if ``library.db`` and ``data.db`` do not belong together.

        Darktable stores the tag assignments in ``library.db`` but the tag names in
        ``data.db``; a ``data.db`` of another installation would import the images
        without their tags. A few stale assignments are tolerated.
        """
        total, unknown = self.tag_link_pairing()
        if total and unknown / total >= MISMATCH_SHARE:
            raise DarktableError(
                f"{unknown} of {total} tag assignments in {self.files.library.name} name tags "
                f"missing in {self.files.data.name}: the two databases do not belong together "
                "(check <Darktable> Library and Data)"
            )
        if unknown:
            log.warning("%d of %d tag assignments name unknown tags", unknown, total)

    def tag_usage(self) -> dict[int, int]:
        """Return the number of images per tag id."""
        return dict(self._conn.execute(queries.TAG_USAGE).fetchall())
