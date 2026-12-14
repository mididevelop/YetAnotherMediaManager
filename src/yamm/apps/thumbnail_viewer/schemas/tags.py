"""Tags: the tag tree, tagging, pasting metadata and copying tags between catalogs."""

from pydantic import BaseModel, Field

from yamm.apps.thumbnail_viewer.schemas.images import TextFields


class TagOut(BaseModel):
    """A tag with direct and hierarchical (incl. sub-tags) image counts."""

    id: int
    path: str
    name: str
    depth: int
    parent_id: int | None
    direct: int
    total: int
    user_created: bool
    synonyms: list[str] = Field(default_factory=list)


class TagCreate(BaseModel):
    """A new tag; ``|`` separates hierarchy levels (``Urlaub|2025``)."""

    path: str = Field(min_length=1, max_length=900)


class TagRename(BaseModel):
    """New name for one level of a YAMM tag."""

    name: str = Field(min_length=1, max_length=100)


class TagSynonyms(BaseModel):
    """All synonyms of a tag (replacing the previous ones)."""

    synonyms: list[str] = Field(default_factory=list, max_length=100)


class TagMerge(BaseModel):
    """The tag another one is merged into."""

    into: int


class TaggingRequest(BaseModel):
    """Add tags (by path, created if needed) and/or remove YAMM assignments (by id)."""

    image_ids: list[int] = Field(min_length=1, max_length=10_000)
    add: list[str] = Field(default_factory=list)
    remove: list[int] = Field(default_factory=list)


class ImageTagsOut(BaseModel):
    """Current tags of one image after a tagging request."""

    tags: list[str]
    user_tags: list[str]
    name_tags: list[str] = Field(default_factory=list)


class TaggingResultOut(BaseModel):
    """Updated tags of the affected images plus the refreshed tag tree."""

    images: dict[int, ImageTagsOut]
    tags: list[TagOut]


class MetadataPasteRequest(BaseModel):
    """Paste copied metadata onto images; omitted (``null``) parts are not pasted."""

    image_ids: list[int] = Field(min_length=1)
    rating: int | None = Field(default=None, ge=0, le=5)
    rejected: bool | None = None
    color_labels: list[int] | None = None
    tags: list[str] | None = None
    #: descriptive fields, set to exactly these values
    texts: dict[str, str] | None = None
    #: labels and tags become exactly the copied ones instead of being added
    replace: bool = False


class PastedImageOut(TextFields):
    """Metadata of one image after pasting."""

    rating: int
    rejected: bool
    color_labels: list[int]
    tags: list[str]
    user_tags: list[str]
    name_tags: list[str] = Field(default_factory=list)


class PasteResultOut(BaseModel):
    """Updated images plus the refreshed tag tree (pasting may create tags)."""

    images: dict[int, PastedImageOut]
    tags: list[TagOut]


class TagPreviewOut(BaseModel):
    """A tag of the source catalog; ``exists``: the target has it already."""

    path: str
    name: str
    depth: int
    images: int
    exists: bool


class TagTransferIn(BaseModel):
    """Tags left out of a transfer (each one alone; the UI adds sub-tags itself)."""

    exclude: list[str] = []


class TagTransferOut(BaseModel):
    """Result of a tag transfer."""

    created: list[str]
    existing: int
    excluded: int
