"""Prompt schema: prompts read from sidecar files and their catalog images.

* ``prompts``          one row per sidecar file (``source_path``), parsed fields plus the
  raw JSON; ``search`` is a generated full-text vector over the effective prompt
* ``prompt_images``    which catalog image a prompt belongs to (one prompt per image,
  a prompt may describe several images, e.g. ``a.jpg`` and ``a.png``)
* ``prompt_suggestions`` prompts converted for another generator (SDXL, Midjourney, ...),
  stored beside the image; the sidecar and the original prompt stay untouched
* ``prompt_favorites`` favorites by ``effective_hash``, so they belong to the prompt
  text and survive re-imports and duplicated sidecars

The sidecar files are only read; YAMM never changes them.
"""

from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Computed,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from yamm.shared.database import Base

#: text search configuration of the generated ``search`` column (prompts are English)
SEARCH_CONFIG = "english"


class Prompt(Base):
    """A prompt read from one sidecar file."""

    __tablename__ = "prompts"
    __table_args__ = (Index("ix_prompts_search", "search", postgresql_using="gin"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    source_path: Mapped[str] = mapped_column(String(4096), unique=True)
    folder: Mapped[str] = mapped_column(String(4096), index=True)
    #: name of the image without extension, from the file content or its name
    key: Mapped[str] = mapped_column(String(1024))
    format: Mapped[str] = mapped_column(String(16))
    #: SHA-1 of the file content: unchanged files are skipped on re-import
    content_hash: Mapped[str] = mapped_column(String(40))
    core: Mapped[str] = mapped_column(Text)
    starter: Mapped[str | None] = mapped_column(Text)
    ending: Mapped[str | None] = mapped_column(Text)
    negative: Mapped[str | None] = mapped_column(Text)
    effective: Mapped[str] = mapped_column(Text)
    effective_hash: Mapped[str] = mapped_column(String(40), index=True)
    model: Mapped[str | None] = mapped_column(String(255))
    sampler: Mapped[str | None] = mapped_column(String(255))
    seed: Mapped[int | None] = mapped_column(BigInteger)
    steps: Mapped[int | None] = mapped_column(Integer)
    cfg_scale: Mapped[float | None] = mapped_column(Float)
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)
    generated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    raw: Mapped[dict[str, Any]] = mapped_column(JSONB)
    search: Mapped[str] = mapped_column(
        TSVECTOR, Computed(f"to_tsvector('{SEARCH_CONFIG}', effective)", persisted=True)
    )
    imported_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class PromptImage(Base):
    """Link between a catalog image and the prompt it was generated with."""

    __tablename__ = "prompt_images"

    image_id: Mapped[int] = mapped_column(
        ForeignKey("catalog_images.id", ondelete="CASCADE"), primary_key=True
    )
    prompt_id: Mapped[int] = mapped_column(ForeignKey("prompts.id", ondelete="CASCADE"), index=True)


class PromptFavorite(Base):
    """A prompt text marked as favorite."""

    __tablename__ = "prompt_favorites"

    effective_hash: Mapped[str] = mapped_column(String(40), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PromptSuggestion(Base):
    """A prompt converted for another image generator, proposed for a catalog image."""

    __tablename__ = "prompt_suggestions"
    __table_args__ = (UniqueConstraint("image_id", "target"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    image_id: Mapped[int] = mapped_column(
        ForeignKey("catalog_images.id", ondelete="CASCADE"), index=True
    )
    #: the prompt converted (kept if the prompt is deleted)
    prompt_id: Mapped[int | None] = mapped_column(ForeignKey("prompts.id", ondelete="SET NULL"))
    #: the generator the text is written for (``sdxl``, ``midjourney``, ``flux``)
    target: Mapped[str] = mapped_column(String(16))
    text: Mapped[str] = mapped_column(Text)
    negative: Mapped[str | None] = mapped_column(Text)
    #: what the target cannot express and was dropped (e.g. sampler, steps)
    notes: Mapped[str | None] = mapped_column(Text)
    #: Hugging Face id of the model that rewrote the text (empty: tidied without it)
    model: Mapped[str | None] = mapped_column(String(255))
    #: how it was made and what goes with it (path, style, tokens, generator values)
    details: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
