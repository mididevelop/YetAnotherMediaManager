"""Catalog images: pages, filters, edits, collections, removal and deletion."""

from datetime import datetime
from typing import Any, Literal, Self

from pydantic import BaseModel, Field, field_validator, model_validator

from yamm.apps.name_tagger.matching import is_artist_path


class UpscaleOut(BaseModel):
    """An existing upscaled version of an image (``url`` serves the file)."""

    id: int
    name: str
    model: str
    scale: int
    url: str


class OriginalOut(BaseModel):
    """The original of an image that points to its upscaled file."""

    path: str
    filename: str
    width: int | None
    height: int | None
    #: how it was upscaled (``None`` if the upscale record is gone)
    model: str | None = None
    scale: int | None = None


class TextFields(BaseModel):
    """Descriptive fields (Darktable's metadata editor); ``""``: cleared in YAMM."""

    title: str | None = None
    description: str | None = None
    creator: str | None = None
    publisher: str | None = None
    rights: str | None = None
    notes: str | None = None


class CameraFields(BaseModel):
    """Camera and exposure; ``exposure_time`` in seconds, ``focal_length`` in mm."""

    camera_maker: str | None = None
    camera_model: str | None = None
    lens: str | None = None
    exposure_time: float | None = None
    aperture: float | None = None
    iso: int | None = None
    focal_length: float | None = None


class LocationOut(BaseModel):
    """Where an image was taken (``specs/gps.md``): degrees (WGS84) and metres."""

    latitude: float
    longitude: float
    #: metres above sea level (``None``: unknown)
    altitude: float | None = None
    #: ``exif``, ``darktable``, ``exchange`` or ``user`` (set by hand)
    source: str | None = None


class SeriesOut(BaseModel):
    """A series of nearly equal images (shown as one stack with its cover)."""

    id: int
    name: str
    #: camera, ai_batch, ai_variation, similar, manual or darktable
    kind: str
    size: int
    cover_id: int | None
    #: place of the image in the series (0 = first; only on an image's series)
    position: int | None = None


class VariantGroupOut(BaseModel):
    """The variant group of an image: the duplicate scan does not pair its images."""

    id: int
    #: images in the group (this one included)
    size: int


class CompanionOut(BaseModel):
    """The JPEG of a RAW+JPEG pair."""

    path: str
    filename: str
    #: size in bytes (read from the file system; ``None``: not found)
    size: int | None = None


class CatalogImageOut(TextFields, CameraFields):
    """An image from the Darktable catalog."""

    id: int
    path: str
    filename: str
    folder: str
    width: int | None
    height: int | None
    taken_at: datetime | None
    #: origin of ``taken_at``: exif, darktable, prompt or file (modification time)
    taken_source: str | None = None
    #: ``image`` or ``video`` (videos show a poster frame and have a ``duration``)
    media_type: str = "image"
    #: length of a video in seconds
    duration: float | None = None
    #: what a browser needs to play a video: ``native`` (plays as it is), ``remux`` or
    #: ``transcode`` (convert first); ``None``: no video or not checked yet
    video_playback: str | None = None
    #: second of a video's poster frame chosen by hand (``None``: chosen by YAMM)
    poster_time: float | None = None
    #: size of the file in bytes (read from the file system; ``None``: not found)
    file_size: int | None = None
    #: the file is a camera RAW file (by its suffix)
    raw: bool = False
    #: the JPEG the camera wrote with the RAW file (shown in its place)
    companion: CompanionOut | None = None
    rating: int
    rejected: bool
    color_labels: list[int]
    tags: list[str]
    #: subset of ``tags`` assigned in YAMM (these can be removed again)
    user_tags: list[str]
    #: those of them given by a name in the path (``specs/namen.md``)
    name_tags: list[str] = Field(default_factory=list)
    #: upscaled versions whose files still exist, newest first
    upscales: list[UpscaleOut] = Field(default_factory=list)
    #: set while the image points to its upscaled file (``path``) instead of the original
    original: OriginalOut | None = None
    #: the file was not found by the last check
    missing: bool = False
    #: ``truncated`` (thumbnail with a grey part) or ``unreadable`` (no thumbnail); ``None``: fine
    file_damage: str | None = None
    #: Pillow's message for ``file_damage``
    file_error: str | None = None
    #: path as stored in Darktable (e.g. ``C:\\...``), to remove the image there
    source_path: str = ""
    #: prompt the image was generated with (details via ``/api/prompts/{id}``)
    prompt_id: int | None = None
    #: generators its prompt was converted for (``sdxl``, ``midjourney``, ``flux``)
    prompt_targets: list[str] = Field(default_factory=list)
    #: cosine distance to the source image (only in similarity results)
    distance: float | None = None
    #: the series the image belongs to
    series: SeriesOut | None = None
    #: the same image in other formats of its export set (Tornado ``img/.png``, ``.webp``;
    #: not in the catalog)
    variants: list[str] = Field(default_factory=list)
    #: the variant group the image belongs to (spec: varianten)
    variant_group: VariantGroupOut | None = None
    #: the file name before YAMM first renamed the file (spec: umbenennen)
    old_name: str | None = None
    #: where it was taken (``None``: unknown or removed by hand)
    location: LocationOut | None = None


class ImagePageOut(BaseModel):
    """One page of search results (the totals are ``null`` when not counted)."""

    total: int | None
    #: bytes of all matching files, and how many of them were not measured yet
    total_size: int | None = None
    unsized: int | None = None
    offset: int
    images: list[CatalogImageOut]


class CameraCountOut(BaseModel):
    """A camera or lens with the number of catalog images taken with it."""

    name: str
    maker: str | None = None
    images: int


class ShotRangeOut(BaseModel):
    """Smallest and largest value of a shot setting in the catalog."""

    min: float
    max: float


class ShotRangesOut(BaseModel):
    """Ranges of the shot settings (``None``: no image has a value)."""

    #: focal length in mm
    focal: ShotRangeOut | None = None
    #: f-number
    aperture: ShotRangeOut | None = None
    iso: ShotRangeOut | None = None
    #: exposure time in seconds
    exposure: ShotRangeOut | None = None


class CamerasOut(BaseModel):
    """Cameras, lenses and shot ranges found in the catalog (for the filter)."""

    cameras: list[CameraCountOut]
    lenses: list[CameraCountOut]
    ranges: ShotRangesOut = Field(default_factory=ShotRangesOut)


class SimilarPageOut(BaseModel):
    """Catalog images visually similar to ``source``, nearest first."""

    source: CatalogImageOut
    #: false: the source has no stored embedding yet (run a duplicate scan of it)
    indexed: bool
    max_distance: float
    images: list[CatalogImageOut]


class SemanticPageOut(BaseModel):
    """One page of catalog images matching a description or an image, nearest first."""

    #: the search text (empty when searching by ``source``)
    query: str
    #: the image whose content is searched (instead of a text)
    source: CatalogImageOut | None = None
    #: false: ``source`` is not analysed yet (nothing can be found)
    indexed: bool = True
    #: analysed images matching the filter (all of them can be paged through)
    total: int = 0
    offset: int = 0
    images: list[CatalogImageOut]
    #: catalog images analysed for the semantic search (only these can be found)
    analysed: int
    #: an analysis is queued or running (more images become searchable)
    analysing: bool = False


class ConvertRequest(BaseModel):
    """Catalog images whose PSD files become JPEG files (others are skipped)."""

    image_ids: list[int] = Field(max_length=100_000)
    #: JPEG quality
    quality: int = Field(default=92, ge=50, le=100)
    #: move the PSD files (with their own sidecars) into the trash folder afterwards
    trash: bool = False


class RepairRequest(BaseModel):
    """Catalog images whose truncated files are repaired (others are skipped)."""

    image_ids: list[int] = Field(max_length=100_000)
    #: ``crop``: cut away the missing part at the bottom; ``rewrite``: keep it (filled)
    mode: Literal["crop", "rewrite"] = "crop"


class CollectionOut(BaseModel):
    """A saved filter or an album."""

    id: int
    name: str
    kind: Literal["filter", "album"] = "filter"
    #: number of images of an album (``None`` for a filter: it is not searched)
    images: int | None = None
    filter: dict[str, Any]
    #: slideshow settings of its own; ``None``: the browser's settings apply
    slideshow: dict[str, Any] | None = None
    updated_at: datetime


class CollectionCreate(BaseModel):
    """Save the UI filter or an album of images under ``name``.

    ``overwrite`` replaces a filter of that name, never an album.
    """

    name: str
    filter: dict[str, Any] | None = None
    #: makes an album of these images, in this order (may be empty)
    image_ids: list[int] | None = Field(default=None, max_length=10_000)
    overwrite: bool = False

    @model_validator(mode="after")
    def _one_kind(self) -> Self:
        if (self.filter is None) == (self.image_ids is None):
            raise ValueError("give either a filter or image_ids")
        return self


class AlbumImagesRequest(BaseModel):
    """Images to put into an album or to take out of it."""

    image_ids: list[int] = Field(min_length=1, max_length=10_000)


class AlbumMove(AlbumImagesRequest):
    """Images of an album to put before another one of it (``None``: to the end)."""

    before_id: int | None = None


class AlbumSortRequest(BaseModel):
    """Write the order of an album anew."""

    by: Literal["name", "taken", "reverse"]


class AlbumAddOut(BaseModel):
    """The album after adding images, with how many it had already."""

    collection: CollectionOut
    added: int
    present: int


class CollectionUpdate(BaseModel):
    """Rename a collection, replace its filter and/or its slideshow settings.

    Only the fields sent change; ``slideshow: null`` removes the collection's settings.
    """

    name: str | None = None
    filter: dict[str, Any] | None = None
    slideshow: dict[str, Any] | None = None


class ImageIdsOut(BaseModel):
    """Ids of all images matching a filter."""

    ids: list[int]


class ImageIdsRequest(BaseModel):
    """Catalog images to act on."""

    image_ids: list[int] = Field(min_length=1)


class DeleteRequest(ImageIdsRequest):
    """Images to delete; ``with_originals`` also moves the originals of upscaled ones."""

    with_originals: bool = False


class PairJoinRequest(BaseModel):
    """The single entries of a RAW file and its JPEG, to be joined to a pair."""

    image_ids: list[int] = Field(min_length=2, max_length=2)


class PairJoinOut(BaseModel):
    """A joined pair: the RAW entry stays, the JPEG's entry is gone."""

    image_id: int
    dropped_id: int


class DetachedOut(BaseModel):
    """A pair split up: the RAW entry and the JPEG's new entry."""

    raw_id: int
    jpeg_id: int


class DetachResultOut(BaseModel):
    """Pairs split up by "Begleitbild lösen"."""

    detached: list[DetachedOut]


class RestoreResultOut(BaseModel):
    """Images pointing to their original again; upscaled files moved into the trash."""

    restored: int
    moved: dict[str, str]
    #: upscaled path → reason; these images keep their upscaled file
    failed: dict[str, str]


class RemoveResultOut(BaseModel):
    """Images removed from the catalog (files untouched)."""

    removed: int


class DeletePreviewOut(BaseModel):
    """Files deleting some images would move into the trash folder."""

    #: image files (one per path, all Darktable versions)
    images: int
    #: every file to move: images, XMP sidecars and prompt JSON files
    files: list[str]
    #: image paths whose file is already gone (only their sidecars move)
    missing: list[str]
    #: images showing an upscaled file whose original exists (``with_originals`` moves it)
    originals: int = 0


class DeleteResultOut(BaseModel):
    """Images deleted: files moved into ``trash_dir`` with their sidecars."""

    images: int
    #: source → target of every moved file (images, XMP and prompt JSON sidecars)
    moved: dict[str, str]
    #: image path → error; these images stay in the catalog
    failed: dict[str, str]
    #: prompts dropped with their JSON files
    prompts: int
    trash_dir: str


class PromptImportRequest(BaseModel):
    """Read prompt sidecars of one folder (below the media roots) or of the whole catalog."""

    folder: str | None = None
    recursive: bool = True


class FilterIn(BaseModel):
    """The catalog filter of the UI (same meaning as the ``/images`` query parameters)."""

    tags: list[str] = Field(default_factory=list)
    match: Literal["all", "any"] = "all"
    children: bool = True
    #: leave out images carrying any of these tags (with sub-tags if ``children``)
    exclude_tags: list[str] = Field(default_factory=list)
    #: images of any of these artists (``artist|<name>``, sub-tags included), ANDed with the rest
    artists: list[str] = Field(default_factory=list, max_length=1000)
    #: images of any of these works or characters (sub-tags included), ANDed with the rest
    works: list[str] = Field(default_factory=list, max_length=1000)
    #: only images without any tag (together with ``tags`` nothing matches)
    untagged: bool = False
    min_rating: int = Field(default=0, ge=0, le=5)
    rating_op: Literal["ge", "eq", "le"] = "ge"
    rejected: bool = False
    rejected_only: bool = False
    colors: list[int] = Field(default_factory=list)
    color_match: Literal["any", "all"] = "any"
    filename: str | None = None
    #: size of the file in bytes, both bounds inclusive
    size_from: int | None = Field(default=None, ge=0)
    size_to: int | None = Field(default=None, ge=0)
    folder: str | None = None
    #: only images in one of these folders (each with its sub-folders if ``recursive``)
    folders: list[str] = Field(default_factory=list, max_length=1000)
    recursive: bool = False
    #: capture date range: ``taken_from`` inclusive, ``taken_to`` exclusive
    taken_from: datetime | None = None
    taken_to: datetime | None = None
    missing: Literal["hide", "show", "only"] = "hide"
    #: only images whose file is truncated or unreadable
    damaged: bool = False
    #: only images of a variant group or below a variant folder
    variants: bool = False
    #: only images or only videos
    media: Literal["image", "video", "pdf", "raw", "convert"] | None = None
    #: only files with this extension (``mkv``, without the dot)
    extension: str | None = Field(default=None, pattern=r"^[A-Za-z0-9]{1,8}$")
    prompt: str | None = None
    prompt_hash: str | None = None
    has_prompt: bool | None = None
    #: with (``True``) or without (``False``) an alternative (converted) prompt
    has_suggestion: bool | None = None
    #: generator settings of the prompt: model, sampler, steps and CFG ranges
    prompt_model: str | None = None
    prompt_sampler: str | None = None
    steps_from: int | None = Field(default=None, ge=0)
    steps_to: int | None = Field(default=None, ge=0)
    cfg_from: float | None = Field(default=None, ge=0)
    cfg_to: float | None = Field(default=None, ge=0)
    paths: list[str] = Field(default_factory=list)
    camera: str | None = None
    lens: str | None = None
    #: shot ranges (``exif_filters``), both bounds inclusive, ``None``: open
    focal_from: float | None = Field(default=None, ge=0)
    focal_to: float | None = Field(default=None, ge=0)
    aperture_from: float | None = Field(default=None, ge=0)
    aperture_to: float | None = Field(default=None, ge=0)
    iso_from: int | None = Field(default=None, ge=0)
    iso_to: int | None = Field(default=None, ge=0)
    #: exposure time in seconds
    exposure_from: float | None = Field(default=None, ge=0)
    exposure_to: float | None = Field(default=None, ge=0)
    #: one image per series (its cover)
    stack: bool = False
    #: only the images of this series
    series_id: int | None = None
    #: only the images of this album (a collection of kind ``album``)
    collection_id: int | None = None
    #: only the images of this topic cluster
    cluster_id: int | None = None
    #: only the images of this variant group
    variant_group_id: int | None = None

    @field_validator("artists")
    @classmethod
    def _only_artists(cls, paths: list[str]) -> list[str]:
        if bad := [p for p in paths if not is_artist_path(p)]:
            raise ValueError(f"not an artist tag (artist|<name>): {', '.join(bad)}")
        return paths

    @field_validator("works")
    @classmethod
    def _no_artists(cls, paths: list[str]) -> list[str]:
        if bad := [p for p in paths if is_artist_path(p)]:
            raise ValueError(f"artists belong into 'artists': {', '.join(bad)}")
        return paths


class ImageSearchRequest(BaseModel):
    """``POST /images``: the filter as a body (a long ``paths`` list does not fit a URL)."""

    filter: FilterIn = Field(default_factory=FilterIn)
    #: a :class:`~yamm.apps.thumbnail_viewer.catalog.SortOrder` value
    order: Literal["taken", "taken_desc", "rating", "size", "name", "album"] = "taken_desc"
    limit: int = Field(default=200, ge=1, le=500)
    offset: int = Field(default=0, ge=0)
    #: ``False`` leaves ``total`` out (the next pages)
    count: bool = True


class SemanticSearchRequest(BaseModel):
    """``POST /images/semantic``: a search text (``q``) or an image (``like``), filtered."""

    filter: FilterIn = Field(default_factory=FilterIn)
    q: str | None = Field(default=None, max_length=500)
    like: int | None = Field(default=None, ge=1)
    limit: int = Field(default=200, ge=1, le=500)
    offset: int = Field(default=0, ge=0)


class ExportRequest(BaseModel):
    """Images to export: explicit ids (e.g. the selection) or a filter (all matches)."""

    image_ids: list[int] = Field(default_factory=list, max_length=100_000)
    filter: FilterIn | None = None


class ImageEditRequest(TextFields):
    """Metadata changes for several images; omitted (``null``) fields stay unchanged.

    A text field set to ``""`` is cleared.
    """

    image_ids: list[int] = Field(min_length=1, max_length=10_000)
    rating: int | None = Field(default=None, ge=0, le=5)
    rejected: bool | None = None
    add_labels: list[int] = Field(default_factory=list)
    remove_labels: list[int] = Field(default_factory=list)


class ImageMetaOut(TextFields):
    """Editable metadata of one image after an edit."""

    rating: int
    rejected: bool
    color_labels: list[int]
