"""ORM models of the duplicate finder: image embeddings and variant groups."""

from datetime import datetime

from pgvector.sqlalchemy import HALFVEC
from sqlalchemy import DateTime, ForeignKey, Index, Integer, Sequence, String, func
from sqlalchemy.orm import Mapped, mapped_column

from yamm.shared.database import Base

EMBEDDING_DIM = 1024
#: extractor of the stored vectors (``features.py``; here, so its name needs no torch)
MODEL_NAME = "resnet50_layer3_gem"


class ImageEmbedding(Base):
    """CNN embedding of an image file, used for duplicate search."""

    __tablename__ = "image_embeddings"
    __table_args__ = (
        Index(
            "ix_image_embeddings_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "halfvec_cosine_ops"},
            # pgvector's defaults, written down so a rebuild is reproducible
            postgresql_with={"m": 16, "ef_construction": 64},
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    file_path: Mapped[str] = mapped_column(String(4096), unique=True)
    embedding: Mapped[list[float]] = mapped_column(HALFVEC(EMBEDDING_DIM))
    model_name: Mapped[str] = mapped_column(String(64))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


#: numbers of new variant groups
VARIANT_GROUP_SEQ = Sequence("catalog_variant_group_seq", metadata=Base.metadata)


class CatalogVariant(Base):
    """A catalog image of a variant group: its images are no duplicates of each other.

    The duplicate scan drops the pairs of images in one group (spec: varianten). An image
    belongs to one group at most; removing it from the catalog removes it from its group.
    """

    __tablename__ = "catalog_variants"

    image_id: Mapped[int] = mapped_column(
        ForeignKey("catalog_images.id", ondelete="CASCADE"), primary_key=True
    )
    group_id: Mapped[int] = mapped_column(Integer, index=True)
