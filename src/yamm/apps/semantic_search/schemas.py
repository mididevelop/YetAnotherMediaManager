"""Pydantic schemas of the semantic search's API."""

from pydantic import BaseModel, Field


class SearchStatsOut(BaseModel):
    """How much of the catalog the search by content knows."""

    #: catalog images with a vector of the configured model
    analysed: int
    #: catalog images (file present and readable) without one
    unanalysed: int
    #: images can be analysed and texts encoded (the ``clip`` extra is installed)
    available: bool
    #: Hugging Face id of the configured model
    model: str


class TagSuggestionsIn(BaseModel):
    """Catalog images to suggest tags for (the first ones count, see ``images``)."""

    image_ids: list[int] = Field(min_length=1, max_length=10_000)


class TagSuggestionOut(BaseModel):
    """A tag worth adding and why."""

    id: int
    path: str
    #: weighted share of the similar tagged images that carry the tag (0..1)
    similar: float | None
    #: how clearly the tag name matches the image content (z-score, from 2 on)
    content: float | None


class TagSuggestionsOut(BaseModel):
    """Tag suggestions for a selection, best first."""

    suggestions: list[TagSuggestionOut]
    #: images the suggestions are made for (the first ones of a big selection)
    images: int
    #: of those, images analysed for the search by content (the others count nothing)
    analysed: int
    #: whether the tag names were compared with the image content (model available)
    content: bool


class ImageTagSuggestionsIn(BaseModel):
    """Catalog images to suggest tags for, each on its own."""

    image_ids: list[int] = Field(min_length=1, max_length=200)


class ImageTagSuggestionsOut(BaseModel):
    """Tag suggestions per image, best first."""

    #: analysed image id -> its suggestions (images without analysis are missing)
    images: dict[int, list[TagSuggestionOut]]
    #: whether the tag names were compared with the image content (model available)
    content: bool
