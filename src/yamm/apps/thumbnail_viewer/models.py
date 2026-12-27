"""Catalog schema of the thumbnail viewer, the primary image catalog of YAMM.

* ``catalog_images``     one row per image (per Darktable version for imported ones)
* ``catalog_tags``       hierarchical tags: full ``path`` (``a|b``), ``parent_id``, ``depth``
* ``catalog_tag_closure`` every (ancestor, descendant) pair incl. itself (depth 0), so a
  filter on ``a`` also matches images tagged ``a|b`` without recursive queries
* ``catalog_image_tags`` M:N assignment with its ``source``; PK (image, tag, source) +
  index (tag, image) serve both "tags of an image" and "images with tag X"
* ``catalog_removed``    Darktable images removed or deleted in YAMM, so a repeated
  Darktable import does not bring them back
* ``catalog_removed_files`` files removed from the catalog in YAMM, so the folder watch
  does not add them again (an explicit folder import does)
* ``catalog_watch_folders`` folders checked regularly for new images (folder watch)
* ``catalog_collections`` saved filters ("collections" in Darktable) and albums, by name;
  ``catalog_collection_images`` lists the images of an album in its order
* ``catalog_series``     series of nearly equal images (burst shots, AI batches): the
  grid shows one stack per series with its cover; the duplicate scan compares covers only
* ``catalog_undo``       changes to catalog images that can be taken back, with the
  state of each image before and after in ``catalog_undo_items``

Data comes from a one-time Darktable import (``darktable_id`` / ``source = 'darktable'``
record the origin) and from YAMM itself (folder import, own tags: ``user_created`` /
``source = 'user'``); both are equal and editable. Darktable is never written to.
"""

from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    false,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from yamm.shared.database import Base

#: the descriptive text fields of an image
TEXT_FIELDS = ("title", "description", "creator", "publisher", "rights", "notes")
#: the camera and exposure fields of an image
CAMERA_FIELDS = (
    "camera_maker",
    "camera_model",
    "lens",
    "exposure_time",
    "aperture",
    "iso",
    "focal_length",
)
#: where an image was taken (``specs/gps.md``): degrees (WGS84) and metres
GPS_FIELDS = ("gps_latitude", "gps_longitude", "gps_altitude")
#: what the file's EXIF data (or Darktable) tells: camera, exposure and position
EXIF_FIELDS = (*CAMERA_FIELDS, *GPS_FIELDS)

#: ``gps_source``: where the position comes from; ``GPS_USER`` with ``NULL`` coordinates
#: means removed by hand (nothing brings it back)
GPS_EXIF = "exif"
GPS_DARKTABLE = "darktable"
GPS_EXCHANGE = "exchange"
GPS_USER = "user"
GPS_SOURCES = (GPS_EXIF, GPS_DARKTABLE, GPS_EXCHANGE, GPS_USER)

SOURCE_DARKTABLE = "darktable"
SOURCE_USER = "user"
#: given by a name in the path (``specs/namen.md``)
SOURCE_NAME = "name"

#: where ``taken_at`` comes from, best first: a better source replaces a worse one only
TAKEN_EXIF = "exif"
TAKEN_DARKTABLE = "darktable"
TAKEN_PROMPT = "prompt"
TAKEN_VIDEO = "video"
TAKEN_PDF = "pdf"
TAKEN_FILE = "file"
#: sources a prompt's creation date may replace
TAKEN_REPLACEABLE = (TAKEN_FILE,)

#: ``catalog_images.media_type``: what the file is (videos show a poster frame as
#: thumbnail, PDFs their first page)
MEDIA_IMAGE = "image"
MEDIA_VIDEO = "video"
MEDIA_PDF = "pdf"
MEDIA_TYPES = (MEDIA_IMAGE, MEDIA_VIDEO, MEDIA_PDF)

#: ``catalog_series.kind``: how a series came about
SERIES_CAMERA = "camera"  # burst shots: same camera and folder, seconds apart
SERIES_AI_BATCH = "ai_batch"  # one prompt, several seeds
SERIES_AI_VARIATION = "ai_variation"  # one seed, slightly changed prompts
SERIES_SIMILAR = "similar"  # no camera or prompt: same folder, close in time and look
SERIES_MANUAL = "manual"
SERIES_DARKTABLE = "darktable"  # a group of the Darktable import
SERIES_KINDS = (
    SERIES_CAMERA,
    SERIES_AI_BATCH,
    SERIES_AI_VARIATION,
    SERIES_SIMILAR,
    SERIES_MANUAL,
    SERIES_DARKTABLE,
)

#: ``file_damage``: the file ends too early; a thumbnail exists (missing part grey)
DAMAGE_TRUNCATED = "truncated"
#: ``file_damage``: the file cannot be read at all, there is no thumbnail
DAMAGE_UNREADABLE = "unreadable"


class CatalogImage(Base):
    """An image known to Darktable."""

    __tablename__ = "catalog_images"
    __table_args__ = (
        Index("ix_catalog_images_folder_taken", "folder", "taken_at"),
        # prefix search for "folder incl. subfolders" (LIKE '/a/b/%') under any collation
        Index(
            "ix_catalog_images_folder_pattern",
            "folder",
            postgresql_ops={"folder": "varchar_pattern_ops"},
        ),
        Index("ix_catalog_images_taken_at", "taken_at"),
        Index("ix_catalog_images_rating", "rating"),
        Index(
            "uq_catalog_images_companion_path",
            "companion_path",
            unique=True,
            postgresql_where=text("companion_path IS NOT NULL"),
        ),
        Index(
            "ix_catalog_images_gps",
            "gps_latitude",
            "gps_longitude",
            postgresql_where=text("gps_latitude IS NOT NULL"),
        ),
        CheckConstraint(
            "gps_latitude BETWEEN -90 AND 90 AND gps_longitude BETWEEN -180 AND 180",
            name="ck_catalog_images_gps_range",
        ),
        CheckConstraint(
            "(gps_latitude IS NULL) = (gps_longitude IS NULL)", name="ck_catalog_images_gps_pair"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    #: ``NULL`` for images added in YAMM (folder import)
    darktable_id: Mapped[int | None] = mapped_column(BigInteger, unique=True)
    path: Mapped[str] = mapped_column(String(4096), index=True)
    source_path: Mapped[str] = mapped_column(String(4096))
    folder: Mapped[str] = mapped_column(String(4096))
    filename: Mapped[str] = mapped_column(String(1024))
    version: Mapped[int] = mapped_column(SmallInteger, default=0)
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)
    #: bytes of the file ``path``; ``NULL``: not measured yet (:mod:`.sizes`)
    file_size: Mapped[int | None] = mapped_column(BigInteger)
    media_type: Mapped[str] = mapped_column(
        String(8), default=MEDIA_IMAGE, server_default=MEDIA_IMAGE
    )
    #: length of a video in seconds
    duration: Mapped[float | None] = mapped_column(Float)
    #: what a browser needs to play a video (``PlaybackPlan``: ``native``, ``remux`` or
    #: ``transcode``), decided by the import; ``NULL``: no video or not decided yet
    video_playback: Mapped[str | None] = mapped_column(String(16))
    #: second of a video whose frame is its poster, chosen by hand; ``NULL``: chosen by
    #: :func:`yamm.shared.video.poster_frame` (skipping dim openings)
    poster_time: Mapped[float | None] = mapped_column(Float)
    taken_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=False))
    #: origin of ``taken_at`` (``TAKEN_*``); ``NULL`` while there is no date
    taken_source: Mapped[str | None] = mapped_column(String(16))
    imported_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=False))
    changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=False))
    rating: Mapped[int] = mapped_column(SmallInteger, default=0)
    rejected: Mapped[bool] = mapped_column(Boolean, default=False)
    color_labels: Mapped[list[int]] = mapped_column(ARRAY(SmallInteger), default=list)
    #: the file was not found by the last check (moved/deleted outside Darktable)
    missing: Mapped[bool] = mapped_column(Boolean, server_default=false(), default=False)
    #: the file could not be read properly (``DAMAGE_*``); ``NULL``: fine or not decoded yet
    file_damage: Mapped[str | None] = mapped_column(String(16))
    #: Pillow's message for ``file_damage``
    file_error: Mapped[str | None] = mapped_column(Text)
    # camera and exposure (from Darktable or EXIF; ``NULL`` when unknown)
    camera_maker: Mapped[str | None] = mapped_column(String(255))
    camera_model: Mapped[str | None] = mapped_column(String(255), index=True)
    lens: Mapped[str | None] = mapped_column(String(255), index=True)
    exposure_time: Mapped[float | None] = mapped_column(Float)
    aperture: Mapped[float | None] = mapped_column(Float)
    iso: Mapped[int | None] = mapped_column(Integer)
    focal_length: Mapped[float | None] = mapped_column(Float)
    # where it was taken (EXIF, Darktable, an exchange or set by hand; ``specs/gps.md``)
    gps_latitude: Mapped[float | None] = mapped_column(Float)
    gps_longitude: Mapped[float | None] = mapped_column(Float)
    #: metres above sea level
    gps_altitude: Mapped[float | None] = mapped_column(Float)
    #: origin of the position (``GPS_*``); ``NULL``: never read from the file
    gps_source: Mapped[str | None] = mapped_column(String(16))
    # descriptive metadata (Darktable's metadata editor); "" = cleared in YAMM, so a
    # repeated Darktable import does not fill it again
    title: Mapped[str | None] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    creator: Mapped[str | None] = mapped_column(Text)
    publisher: Mapped[str | None] = mapped_column(Text)
    rights: Mapped[str | None] = mapped_column(Text)
    notes: Mapped[str | None] = mapped_column(Text)
    # set while the image points to an upscaled file next to its original (``path``);
    # restoring the original copies them back
    original_path: Mapped[str | None] = mapped_column(String(4096), index=True)
    original_width: Mapped[int | None] = mapped_column(Integer)
    original_height: Mapped[int | None] = mapped_column(Integer)
    #: the JPEG the camera wrote next to the RAW file ``path`` (same name, same folder):
    #: shown instead of the RAW preview and moved, removed and deleted with it
    companion_path: Mapped[str | None] = mapped_column(Text)
    #: the series the image belongs to (at most one) and its place in it (0 = first)
    series_id: Mapped[int | None] = mapped_column(
        ForeignKey("catalog_series.id", ondelete="SET NULL"), index=True
    )
    series_pos: Mapped[int | None] = mapped_column(Integer)
    synced_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class CatalogTag(Base):
    """A tag; parent levels missing in Darktable are stored with ``darktable_id = NULL``."""

    __tablename__ = "catalog_tags"
    __table_args__ = (Index("ix_catalog_tags_name_lower", text("lower(name)")),)

    id: Mapped[int] = mapped_column(primary_key=True)
    darktable_id: Mapped[int | None] = mapped_column(BigInteger, unique=True)
    path: Mapped[str] = mapped_column(Text, unique=True)
    name: Mapped[str] = mapped_column(Text)
    parent_id: Mapped[int | None] = mapped_column(
        ForeignKey("catalog_tags.id", ondelete="CASCADE"), index=True
    )
    depth: Mapped[int] = mapped_column(SmallInteger, default=0)
    synonyms: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    #: created in YAMM (possibly also known to Darktable later); kept across syncs
    user_created: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())


class CatalogTagClosure(Base):
    """Transitive closure of the tag hierarchy (including self-pairs with depth 0)."""

    __tablename__ = "catalog_tag_closure"
    __table_args__ = (Index("ix_catalog_tag_closure_descendant", "descendant_id", "ancestor_id"),)

    ancestor_id: Mapped[int] = mapped_column(
        ForeignKey("catalog_tags.id", ondelete="CASCADE"), primary_key=True
    )
    descendant_id: Mapped[int] = mapped_column(
        ForeignKey("catalog_tags.id", ondelete="CASCADE"), primary_key=True
    )
    depth: Mapped[int] = mapped_column(SmallInteger)


class CatalogImageTag(Base):
    """Assignment of a tag to an image."""

    __tablename__ = "catalog_image_tags"
    __table_args__ = (
        Index("ix_catalog_image_tags_tag_image", "tag_id", "image_id"),
        CheckConstraint(
            f"source IN ('{SOURCE_DARKTABLE}', '{SOURCE_USER}', '{SOURCE_NAME}')",
            name="ck_catalog_image_tags_source",
        ),
    )

    image_id: Mapped[int] = mapped_column(
        ForeignKey("catalog_images.id", ondelete="CASCADE"), primary_key=True
    )
    tag_id: Mapped[int] = mapped_column(
        ForeignKey("catalog_tags.id", ondelete="CASCADE"), primary_key=True
    )
    source: Mapped[str] = mapped_column(
        String(16), primary_key=True, default=SOURCE_DARKTABLE, server_default=SOURCE_DARKTABLE
    )


class CatalogRemoved(Base):
    """A Darktable image removed from the catalog (or deleted) in YAMM."""

    __tablename__ = "catalog_removed"

    darktable_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    path: Mapped[str] = mapped_column(String(4096))
    #: ``remove`` (catalog only) or ``delete`` (file moved to the trash)
    action: Mapped[str] = mapped_column(String(16))
    removed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CatalogRemovedFile(Base):
    """A file removed from the catalog in YAMM; the folder watch leaves it out."""

    __tablename__ = "catalog_removed_files"

    path: Mapped[str] = mapped_column(Text, primary_key=True)
    removed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CatalogWatchFolder(Base):
    """A folder checked regularly for new images, which are then imported."""

    __tablename__ = "catalog_watch_folders"

    id: Mapped[int] = mapped_column(primary_key=True)
    path: Mapped[str] = mapped_column(Text, unique=True)
    recursive: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    #: the last check, the new images it found and why it failed (folder not reachable)
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    found: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    error: Mapped[str | None] = mapped_column(Text)


#: the kinds of a collection: a saved filter, or an album (a list of images in its order)
COLLECTION_FILTER = "filter"
COLLECTION_ALBUM = "album"


class CatalogCollection(Base):
    """A saved filter of the catalog UI or an album (``specs/alben.md``), by name."""

    __tablename__ = "catalog_collections"
    __table_args__ = (
        CheckConstraint("kind IN ('filter', 'album')", name="ck_catalog_collections_kind"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), unique=True)
    #: :data:`COLLECTION_FILTER` or :data:`COLLECTION_ALBUM`; never changes
    kind: Mapped[str] = mapped_column(
        String(16), default=COLLECTION_FILTER, server_default=COLLECTION_FILTER
    )
    #: the UI's filter object (tags, rating, labels, folder, dates, prompt, order, …); an
    #: album does not use it
    filter: Mapped[dict[str, Any]] = mapped_column(JSONB)
    #: the UI's slideshow settings of this collection (none: those of the browser)
    slideshow: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class CatalogCollectionImage(Base):
    """An image of an album at its place (``pos`` may have gaps, see :mod:`~.albums`)."""

    __tablename__ = "catalog_collection_images"
    __table_args__ = (Index("ix_catalog_collection_images_pos", "collection_id", "pos"),)

    collection_id: Mapped[int] = mapped_column(
        ForeignKey("catalog_collections.id", ondelete="CASCADE"), primary_key=True
    )
    image_id: Mapped[int] = mapped_column(
        ForeignKey("catalog_images.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    pos: Mapped[int] = mapped_column(Integer)


class CatalogSeries(Base):
    """A series of nearly equal images, shown as one stack with its cover image.

    Series of fewer than two images are dissolved (:func:`~.series.prune_series`).
    """

    __tablename__ = "catalog_series"
    __table_args__ = (
        CheckConstraint(
            "kind IN (" + ", ".join(f"'{k}'" for k in SERIES_KINDS) + ")",
            name="ck_catalog_series_kind",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(16))
    #: the image the stack shows; ``NULL`` only until the next prune picks the first one
    cover_id: Mapped[int | None] = mapped_column(
        ForeignKey("catalog_images.id", ondelete="SET NULL", use_alter=True)
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CatalogUndo(Base):
    """A change to catalog images that can be taken back (:mod:`~.undo`)."""

    __tablename__ = "catalog_undo"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
    #: ``edit``, ``tagging``, ``paste`` or ``remove``
    action: Mapped[str] = mapped_column(String(16))
    #: key the browser gives an action: the requests of one action (a large selection is
    #: sent in parts) share the entry, and the browser takes it back by this key
    undo_group: Mapped[str | None] = mapped_column(String(64), unique=True)
    label: Mapped[str] = mapped_column(Text)
    images: Mapped[int] = mapped_column(Integer)
    undone_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    #: what taking it back did: ``{"restored": n, "skipped": m}``
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB)


class CatalogUndoItem(Base):
    """The state of one image before (and after) an undoable change.

    No foreign key to ``catalog_images``: after a removal the image row is gone.
    """

    __tablename__ = "catalog_undo_items"

    undo_id: Mapped[int] = mapped_column(
        ForeignKey("catalog_undo.id", ondelete="CASCADE"), primary_key=True
    )
    image_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    before: Mapped[dict[str, Any]] = mapped_column(JSONB)
    after: Mapped[dict[str, Any] | None] = mapped_column(JSONB)


class CatalogRenameRun(Base):
    """One run of renaming files to the scheme (:mod:`~.renaming`); kept for good."""

    __tablename__ = "catalog_rename_runs"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
    #: the folder renamed, or a label for a selection of images
    label: Mapped[str] = mapped_column(Text)
    #: catalog images and files (with sidecars and variants) renamed
    images: Mapped[int] = mapped_column(Integer, default=0)
    files: Mapped[int] = mapped_column(Integer, default=0)
    reverted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    #: what taking it back did: ``{"restored": n, "skipped": [paths]}``
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB)


class CatalogRename(Base):
    """A file a run renamed; ``image_id`` is set for the catalog image itself.

    The old name stays findable (catalog filter, image info) and the run can be taken back.
    """

    __tablename__ = "catalog_renames"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    run_id: Mapped[int] = mapped_column(
        ForeignKey("catalog_rename_runs.id", ondelete="CASCADE"), index=True
    )
    image_id: Mapped[int | None] = mapped_column(
        ForeignKey("catalog_images.id", ondelete="SET NULL"), index=True
    )
    old_path: Mapped[str] = mapped_column(Text)
    new_path: Mapped[str] = mapped_column(Text)
