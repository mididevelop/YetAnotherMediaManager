"""ORM model remembering which image was upscaled to which file."""

from datetime import datetime

from sqlalchemy import DateTime, SmallInteger, String, func
from sqlalchemy.orm import Mapped, mapped_column

from yamm.shared.database import Base


class UpscaleResult(Base):
    """One upscaled output file and the image it was made from."""

    __tablename__ = "upscale_results"

    id: Mapped[int] = mapped_column(primary_key=True)
    source_path: Mapped[str] = mapped_column(String(4096), index=True)
    output_path: Mapped[str] = mapped_column(String(4096), unique=True)
    model: Mapped[str] = mapped_column(String(128))
    scale: Mapped[int] = mapped_column(SmallInteger)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
