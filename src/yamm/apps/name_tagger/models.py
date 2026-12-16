"""ORM models of the names found in file and folder names (``specs/namen.md``)."""

from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    false,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from yamm.shared.database import Base


class CatalogNameRule(Base):
    """A folder whose sub-folders are named after artists, series or characters."""

    __tablename__ = "catalog_name_rules"

    dir: Mapped[str] = mapped_column(Text, primary_key=True)
    #: what the folders of each level below ``dir`` are (a name kind, empty: nothing)
    levels: Mapped[list[str]] = mapped_column(ARRAY(Text))


class CatalogName(Base):
    """A name that stands for a tag, proposed, approved or ignored."""

    __tablename__ = "catalog_names"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('artist', 'series', 'character', 'other')", name="ck_catalog_names_kind"
        ),
        CheckConstraint(
            "state IN ('proposed', 'approved', 'ignored')", name="ck_catalog_names_state"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(16))
    label: Mapped[str] = mapped_column(Text)
    #: other ways to write it, as they occur in file and folder names
    spellings: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list, server_default="{}")
    #: the series a character belongs to
    series_id: Mapped[int | None] = mapped_column(
        ForeignKey("catalog_names.id", ondelete="CASCADE"), index=True
    )
    #: the tag to use instead of the one made from kind, series and label
    tag_path: Mapped[str | None] = mapped_column(Text)
    #: the tag of an approved name (``NULL`` again once that tag is deleted)
    tag_id: Mapped[int | None] = mapped_column(
        ForeignKey("catalog_tags.id", ondelete="SET NULL"), index=True
    )
    state: Mapped[str] = mapped_column(String(16), default="proposed", server_default="proposed")
    #: counts wherever it occurs, not only in its own folder or next to its series
    anywhere: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    #: ``tag_path`` is an existing tag with a similar name: a guess to be checked
    similar: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    #: images the name matches, those of them outside its own folder, and images where it
    #: occurs but does not count (as of the last run)
    images: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    elsewhere: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    unsure: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CatalogNameTag(Base):
    """A tag a name already gave an image: one removed by hand is not given again."""

    __tablename__ = "catalog_name_tags"

    image_id: Mapped[int] = mapped_column(
        ForeignKey("catalog_images.id", ondelete="CASCADE"), primary_key=True
    )
    tag_id: Mapped[int] = mapped_column(
        ForeignKey("catalog_tags.id", ondelete="CASCADE"), primary_key=True, index=True
    )


class CatalogArtist(Base):
    """Cover image and pinning of an artist tag of the overview (``specs/artists.md``).

    A row exists only while one of them is set; it belongs to the tag, so it follows a
    renamed tag and goes with a deleted one.
    """

    __tablename__ = "catalog_artists"

    tag_id: Mapped[int] = mapped_column(
        ForeignKey("catalog_tags.id", ondelete="CASCADE"), primary_key=True
    )
    #: the cover chosen by hand (stays while it is invalid: it counts again once valid)
    cover_id: Mapped[int | None] = mapped_column(
        ForeignKey("catalog_images.id", ondelete="SET NULL")
    )
    #: pinned since (``NULL``: not pinned)
    pinned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
