"""ORM model for the image embeddings of the semantic search."""

from datetime import datetime

from pgvector.sqlalchemy import HALFVEC
from sqlalchemy import (
    ARRAY,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    false,
    func,
)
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
            postgresql_ops={"embedding": "halfvec_cosine_ops"},
            # pgvector's defaults, written down so a rebuild is reproducible
            postgresql_with={"m": 16, "ef_construction": 64},
        ),
    )

    image_id: Mapped[int] = mapped_column(
        ForeignKey("catalog_images.id", ondelete="CASCADE"), primary_key=True
    )
    embedding: Mapped[list[float]] = mapped_column(HALFVEC(CLIP_EMBEDDING_DIM))
    model_name: Mapped[str] = mapped_column(String(128))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class PromptClipEmbedding(Base):
    """SigLIP embedding of a prompt text (its main part), for how well images fit it.

    Keyed by the prompt's ``effective_hash``: every sidecar with the same text shares it.
    """

    __tablename__ = "prompt_clip_embeddings"

    effective_hash: Mapped[str] = mapped_column(String(40), primary_key=True)
    embedding: Mapped[list[float]] = mapped_column(HALFVEC(CLIP_EMBEDDING_DIM))
    model_name: Mapped[str] = mapped_column(String(128))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class PromptPhraseEmbedding(Base):
    """SigLIP embedding of a phrase of the prompts, for their coverage.

    Keyed by the phrase (``prompt_manager.coverage``): prompts share their phrases.
    """

    __tablename__ = "prompt_phrase_embeddings"

    phrase: Mapped[str] = mapped_column(Text, primary_key=True)
    embedding: Mapped[list[float]] = mapped_column(HALFVEC(CLIP_EMBEDDING_DIM))
    model_name: Mapped[str] = mapped_column(String(128))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class PromptVariantEmbedding(Base):
    """SigLIP embedding of a prompt with the alternatives an image shows, for its fit.

    Keyed by the SHA-256 of the text (``semantic_search.variant_fit``): images showing the
    same alternatives of a prompt share one.
    """

    __tablename__ = "prompt_variant_embeddings"

    text_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    embedding: Mapped[list[float]] = mapped_column(HALFVEC(CLIP_EMBEDDING_DIM))
    model_name: Mapped[str] = mapped_column(String(128))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class ImageCluster(Base):
    """A topic: images whose content is alike, found by clustering the SigLIP vectors."""

    __tablename__ = "image_clusters"

    id: Mapped[int] = mapped_column(primary_key=True)
    #: from the most common tags of its images (``Thema N`` without), or given by hand
    name: Mapped[str] = mapped_column(String(200))
    #: the name was given by hand (a rebuild hands it on, see ``clusters``)
    renamed: Mapped[bool] = mapped_column(Boolean, server_default=false(), default=False)
    #: names the image model proposed (best first); gone once the topic is named by hand
    suggestions: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list, server_default="{}")
    size: Mapped[int] = mapped_column(Integer)
    #: the image nearest to the centre of the cluster
    cover_id: Mapped[int | None] = mapped_column(
        ForeignKey("catalog_images.id", ondelete="SET NULL")
    )
    model_name: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ImageClusterMember(Base):
    """The cluster an image belongs to (an image is in at most one)."""

    __tablename__ = "image_cluster_members"

    image_id: Mapped[int] = mapped_column(
        ForeignKey("catalog_images.id", ondelete="CASCADE"), primary_key=True
    )
    cluster_id: Mapped[int] = mapped_column(
        ForeignKey("image_clusters.id", ondelete="CASCADE"), index=True
    )
