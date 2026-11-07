"""ORM model of the tags the vision-language model proposes for catalog images."""

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, func
from sqlalchemy.orm import Mapped, mapped_column

from yamm.shared.database import Base


class TagProposal(Base):
    """A tag the model chose for an image (proposal only; deleted with image or tag)."""

    __tablename__ = "tag_proposals"

    image_id: Mapped[int] = mapped_column(
        ForeignKey("catalog_images.id", ondelete="CASCADE"), primary_key=True
    )
    tag_id: Mapped[int] = mapped_column(
        ForeignKey("catalog_tags.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    #: Hugging Face id of the model that chose the tag
    model: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
