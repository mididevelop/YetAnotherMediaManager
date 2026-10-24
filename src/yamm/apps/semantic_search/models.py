"""ORM model for the image embeddings of the semantic search."""

from datetime import datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import DateTime, ForeignKey, Index, String, func
from sqlalchemy.orm import Mapped, mapped_column

from yamm.shared.database import Base

#: features of SigLIP 2 base (``<Search> Model`` must yield as many)
CLIP_EMBEDDING_DIM = 768


class ImageClipEmbedding(Base):
    """SigLIP embedding of a catalog image (deleted with the image)."""

    __tablename__ = "image_clip_embeddings"
    __table_args__ = (
        Index(
            "ix_image_clip_embeddings_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )

    image_id: Mapped[int] = mapped_column(
        ForeignKey("catalog_images.id", ondelete="CASCADE"), primary_key=True
    )
    embedding: Mapped[list[float]] = mapped_column(Vector(CLIP_EMBEDDING_DIM))
    model_name: Mapped[str] = mapped_column(String(128))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
