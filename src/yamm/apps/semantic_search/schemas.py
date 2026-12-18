"""Pydantic schemas of the semantic search's API."""

from datetime import datetime

from pydantic import BaseModel, Field

from yamm.apps.thumbnail_viewer.schemas import FilterIn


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
    #: the vision-language model chose the tag
    vlm: bool = False
    #: the word of the tag (its name or a synonym) found in the image's prompt
    prompt: str | None = None
    #: the words of the tag (its name or a synonym) found in the image's file name
    file: str | None = None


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


class TasteImageOut(BaseModel):
    """An unrated image and the probability that you like it."""

    id: int
    path: str
    probability: float


class TasteOut(BaseModel):
    """What the taste profile (learnt from ratings and rejects) finds among unrated images."""

    #: enough liked and rejected examples for a profile
    ready: bool
    liked: int
    rejected: int
    #: examples of each kind needed
    needed: int
    #: unrated images with a vector (scored)
    unrated: int
    #: quality on held-out examples (``None`` while not ready)
    accuracy: float | None = None
    auc: float | None = None
    #: probable rejects / favourites, most certain first (at most 1000 each)
    rejects: list[TasteImageOut] = []
    favorites: list[TasteImageOut] = []
    rejects_total: int = 0
    favorites_total: int = 0


class OutlierOut(BaseModel):
    """An image far from the centre of its series."""

    id: int
    path: str
    distance: float


class SeriesOutliersOut(BaseModel):
    """Images of a series that do not fit it."""

    #: images of the series with a vector (at least 4 are needed)
    analysed: int
    images: int
    outliers: list[OutlierOut]


class PoorFitOut(BaseModel):
    """An image that fits its prompt clearly worse than usual."""

    id: int
    path: str
    #: cosine similarity of image and prompt
    fit: float
    #: robust z-score against the images of its prompt (or all), negative
    z: float
    #: analysed images of its prompt text
    group: int


class PromptFitOut(BaseModel):
    """How well the catalog's images fit their prompts."""

    #: images with a prompt whose image and prompt text are both analysed
    images: int
    #: images with a prompt still to analyse
    missing: int
    poor: list[PoorFitOut]
    poor_total: int


class CoveragePieceOut(BaseModel):
    """A piece of the prompt and what the image says about it."""

    #: characters ``start:end`` of the coverage's ``text``
    start: int
    end: int
    phrase: str
    #: ``phrase``, ``variant`` or ``technical``
    kind: str
    #: number of the variant group (variants only)
    group: int | None
    #: ``clear``, ``weaker``, ``neutral``, ``chosen``, ``not_chosen``, ``unclear``,
    #: ``technical``
    verdict: str
    #: z-score against the catalog
    z: float | None
    #: robust z-score among the images of the prompt text
    peer_z: float | None


class PromptCoverageOut(BaseModel):
    """Which parts of its prompt an image shows."""

    image_id: int
    #: the text the pieces point into (the prompt's main part, else all of it)
    text: str
    #: image and phrases are analysed (else every piece is neutral)
    analysed: bool
    #: analysed images of the prompt text, the image included
    group: int
    pieces: list[CoveragePieceOut]


class VariantImageOut(BaseModel):
    """The alternatives an image of a prompt text shows."""

    id: int
    path: str
    rating: int
    rejected: bool
    #: per variant group the index of the alternative shown; ``None``: unclear
    chosen: list[int | None]


class PromptVariantsOut(BaseModel):
    """Which alternative of each variant group ``{a|b}`` the images of a prompt show."""

    #: per variant group its alternatives as written in the prompt
    groups: list[list[str]]
    #: every alternative is analysed (else nothing is chosen)
    analysed: bool
    images: list[VariantImageOut]


class PhraseEffectOut(BaseModel):
    """How much more the images of a phrase's prompts show it than the others."""

    phrase: str
    #: difference of the mean similarities, in standard deviations
    effect: float
    images: int
    texts: int


class AlternativeOut(BaseModel):
    """An alternative of the variant groups and the images showing it."""

    phrase: str
    images: int
    rated: int
    mean_rating: float | None
    good: int
    rejected: int
    #: its files (at most 1000), to show them in the catalog
    paths: list[str]


class CoverageReportOut(BaseModel):
    """The prompt coverage of the catalog."""

    images: int
    missing_images: int
    missing_phrases: int
    #: phrases whose effect was judged
    judged: int
    #: settings the lists depend on
    min_texts: int
    no_effect: float
    weakest: list[PhraseEffectOut]
    strongest: list[PhraseEffectOut]
    alternatives: list[AlternativeOut]
    unclear: int


class ClusterOut(BaseModel):
    """A topic: images with alike content."""

    id: int
    name: str
    size: int
    #: the image nearest to the centre (the thumbnail of the topic)
    cover_id: int | None
    created_at: datetime
    #: the name was given by hand (a rebuild keeps it for the topic with mostly its images)
    renamed: bool
    #: names proposed by the image model, best first
    suggestions: list[str] = []


class ClustersOut(BaseModel):
    """The stored topics, biggest first."""

    clusters: list[ClusterOut]
    #: analysed images with their file present (what a rebuild clusters)
    analysed: int


class ClusterRequest(BaseModel):
    """Rebuild the topics."""

    #: clusters to look for (``None``: about √(n/2) of the images, 4 to 60)
    count: int | None = Field(default=None, ge=2, le=200)
    #: the images to group (``None``: all but rejected ones); missing files are left out
    filter: FilterIn | None = None


class ClusterTagRequest(BaseModel):
    """Tag all images of a topic."""

    #: tag path (levels separated by ``|``), created if needed
    path: str = Field(min_length=1, max_length=1000)


class ClusterTagOut(BaseModel):
    """The tag given to the images of a topic."""

    path: str
    #: images that did not have the tag before
    added: int


class ClusterRenameRequest(BaseModel):
    """Rename a topic."""

    #: the new name (blank: named from the tags of its images again)
    name: str = Field(max_length=200)
