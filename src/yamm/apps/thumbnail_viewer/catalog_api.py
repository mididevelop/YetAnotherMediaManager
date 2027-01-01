"""Catalog read and tagging endpoints (``/api/catalog``) of the thumbnail viewer.

Search, tags (create/rename/delete, assign/remove), metadata paste, cameras, folders,
stats, similar images, the search by content and the catalog files and thumbnails
(served by image id).
Imports, edits, removal, exports and saved filters live in :mod:`manage_api`.
"""

import asyncio
from collections.abc import Generator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime
from pathlib import Path, PurePath
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import PlainTextResponse
from PIL import UnidentifiedImageError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.duplicate_finder.similar import DEFAULT_SIMILAR_DISTANCE, similar_catalog_images
from yamm.apps.duplicate_finder.variants import VariantGroup, variant_groups_of_images
from yamm.apps.name_tagger.matching import is_artist_path
from yamm.apps.prompt_manager.queries import (
    prompt_ids_of_images,
    suggestion_targets_of_images,
)
from yamm.apps.semantic_search.analysis import CLIP_MISSING, SemanticSearch
from yamm.apps.semantic_search.search import (
    DEFAULT_LIMIT,
    analysed_images,
    image_vector,
    nearest_images,
)
from yamm.apps.thumbnail_viewer.catalog import (
    FileDamage,
    ImageFilter,
    ImageTags,
    MissingMode,
    RatingOp,
    SortOrder,
    camera_counts,
    catalog_stats,
    folder_counts,
    get_image,
    image_id_query,
    mark_damage,
    matching_image_ids,
    search_images,
    shot_ranges,
    tag_tree,
    tags_of_images,
    unreachable_folders,
)
from yamm.apps.thumbnail_viewer.deps import (
    AppState,
    SessionDep,
    StateDep,
    UndoGroup,
)
from yamm.apps.thumbnail_viewer.editing import MetadataPaste, paste_metadata
from yamm.apps.thumbnail_viewer.filters import to_filter
from yamm.apps.thumbnail_viewer.locations import location_record
from yamm.apps.thumbnail_viewer.models import (
    CAMERA_FIELDS,
    DAMAGE_UNREADABLE,
    TEXT_FIELDS,
    CatalogImage,
)
from yamm.apps.thumbnail_viewer.renaming import old_names
from yamm.apps.thumbnail_viewer.schemas import (
    CameraCountOut,
    CamerasOut,
    CatalogImageOut,
    CatalogStatsOut,
    CompanionOut,
    FilterIn,
    FolderOut,
    ImageIdsOut,
    ImagePageOut,
    ImageSearchRequest,
    ImageTagsOut,
    LocationOut,
    MetadataPasteRequest,
    OriginalOut,
    PastedImageOut,
    PasteResultOut,
    SemanticPageOut,
    SemanticSearchRequest,
    SeriesOut,
    ShotRangeOut,
    ShotRangesOut,
    SimilarPageOut,
    TagCreate,
    TaggingRequest,
    TaggingResultOut,
    TagMerge,
    TagOut,
    TagRename,
    TagSynonyms,
    UnreachableFolderOut,
    UpscaleOut,
    VariantGroupOut,
)
from yamm.apps.thumbnail_viewer.series import SeriesInfo, series_of_images
from yamm.apps.thumbnail_viewer.tagging import (
    TaggingError,
    TagNotFoundError,
    assign_tags,
    delete_tag,
    ensure_tags,
    merge_tag,
    rename_tag,
    set_synonyms,
    unassign_tags,
)
from yamm.apps.thumbnail_viewer.thumbnail_cache import image_thumbnail
from yamm.apps.thumbnail_viewer.undo import ACTION_PASTE, ACTION_TAGGING, capture, record_changes
from yamm.apps.thumbnail_viewer.upscale_api import originals_by_image, upscales_by_image
from yamm.shared.cached_files import cached_file
from yamm.shared.export_sets import variants_of
from yamm.shared.file_response import AbortableFileResponse
from yamm.shared.files import file_sizes, is_raw, needs_rendering
from yamm.shared.logging import get_logger
from yamm.shared.media import in_container
from yamm.shared.raw import raw_installed
from yamm.shared.thumbnails import DISPLAY_SIZE
from yamm.shared.video import video_installed

log = get_logger(__name__)

router = APIRouter(prefix="/api/catalog", tags=["catalog"])


def _image_out(
    image: CatalogImage,
    tags: ImageTags,
    upscales: list[UpscaleOut] | None = None,
    prompt_id: int | None = None,
    original: OriginalOut | None = None,
    series: SeriesInfo | None = None,
    variants: Sequence[Path] = (),
    prompt_targets: Sequence[str] = (),
    file_size: int | None = None,
    companion_size: int | None = None,
    variant_group: VariantGroup | None = None,
    old_name: str | None = None,
) -> CatalogImageOut:
    companion = None
    if image.companion_path:
        name = PurePath(image.companion_path).name
        companion = CompanionOut(path=image.companion_path, filename=name, size=companion_size)
    return CatalogImageOut(
        id=image.id,
        path=image.path,
        filename=image.filename,
        folder=image.folder,
        width=image.width,
        height=image.height,
        taken_at=image.taken_at,
        taken_source=image.taken_source,
        media_type=image.media_type,
        duration=image.duration,
        video_playback=image.video_playback,
        poster_time=image.poster_time,
        file_size=file_size,
        raw=is_raw(Path(image.path)),
        companion=companion,
        rating=image.rating,
        rejected=image.rejected,
        color_labels=list(image.color_labels),
        tags=tags.all,
        user_tags=tags.user,
        name_tags=tags.names,
        upscales=upscales or [],
        original=original,
        missing=image.missing,
        file_damage=image.file_damage,
        file_error=image.file_error,
        source_path=image.source_path,
        prompt_id=prompt_id,
        prompt_targets=list(prompt_targets),
        series=SeriesOut(**asdict(series)) if series else None,
        variants=[str(v) for v in variants],
        variant_group=(
            VariantGroupOut(id=variant_group.group_id, size=variant_group.images)
            if variant_group
            else None
        ),
        old_name=old_name,
        location=LocationOut(**record) if (record := location_record(image)) else None,
        **{f: getattr(image, f) for f in (*CAMERA_FIELDS, *TEXT_FIELDS)},
    )


def image_filter_query(
    tags: Annotated[list[str], Query()] = [],  # noqa: B006 - FastAPI copies defaults
    match: Annotated[str, Query(pattern="^(all|any)$")] = "all",
    children: bool = True,
    exclude: Annotated[list[str], Query()] = [],  # noqa: B006
    artist: Annotated[list[str], Query()] = [],  # noqa: B006
    work: Annotated[list[str], Query()] = [],  # noqa: B006
    untagged: bool = False,
    min_rating: Annotated[int, Query(ge=0, le=5)] = 0,
    rating_op: RatingOp = RatingOp.GE,
    rejected: bool = False,
    rejected_only: bool = False,
    colors: Annotated[list[int], Query()] = [],  # noqa: B006
    color_match: Annotated[str, Query(pattern="^(any|all)$")] = "any",
    filename: str | None = None,
    size_from: Annotated[int | None, Query(ge=0)] = None,
    size_to: Annotated[int | None, Query(ge=0)] = None,
    folder: str | None = None,
    recursive: bool = False,
    taken_from: datetime | None = None,
    taken_to: datetime | None = None,
    missing: MissingMode = MissingMode.HIDE,
    damaged: bool = False,
    variants: bool = False,
    media: Annotated[str | None, Query(pattern="^(image|video|pdf|raw|convert)$")] = None,
    extension: Annotated[str | None, Query(pattern="^[A-Za-z0-9]{1,8}$")] = None,
    prompt: str | None = None,
    prompt_hash: str | None = None,
    has_prompt: bool | None = None,
    has_suggestion: bool | None = None,
    prompt_model: str | None = None,
    prompt_sampler: str | None = None,
    steps_from: Annotated[int | None, Query(ge=0)] = None,
    steps_to: Annotated[int | None, Query(ge=0)] = None,
    cfg_from: Annotated[float | None, Query(ge=0)] = None,
    cfg_to: Annotated[float | None, Query(ge=0)] = None,
    paths: Annotated[list[str], Query()] = [],  # noqa: B006
    camera: str | None = None,
    lens: str | None = None,
    focal_from: Annotated[float | None, Query(ge=0)] = None,
    focal_to: Annotated[float | None, Query(ge=0)] = None,
    aperture_from: Annotated[float | None, Query(ge=0)] = None,
    aperture_to: Annotated[float | None, Query(ge=0)] = None,
    iso_from: Annotated[int | None, Query(ge=0)] = None,
    iso_to: Annotated[int | None, Query(ge=0)] = None,
    exposure_from: Annotated[float | None, Query(ge=0)] = None,
    exposure_to: Annotated[float | None, Query(ge=0)] = None,
    stack: bool = False,
    series: int | None = None,
    cluster: int | None = None,
    collection: int | None = None,
    variant_group: int | None = None,
) -> ImageFilter:
    """Build the catalog filter from the query parameters (shared by the image lists)."""
    if bad := [p for p in artist if not is_artist_path(p)]:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"Kein Artist-Tag (artist|<Name>): {', '.join(bad)}",
        )
    if bad := [p for p in work if is_artist_path(p)]:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"Artists gehören ins Feld artist: {', '.join(bad)}",
        )
    return ImageFilter(
        tags=tuple(tags),
        match_all=match == "all",
        include_children=children,
        exclude_tags=tuple(exclude),
        artists=tuple(artist),
        works=tuple(work),
        untagged_only=untagged,
        min_rating=min_rating,
        rating_op=rating_op,
        include_rejected=rejected,
        only_rejected=rejected_only,
        color_labels=tuple(colors),
        colors_match_all=color_match == "all",
        filename=filename,
        size_from=size_from,
        size_to=size_to,
        folder=folder,
        recursive=recursive,
        taken_from=taken_from,
        taken_to=taken_to,
        missing=missing,
        damaged_only=damaged,
        variants_only=variants,
        media_type=media,
        extension=extension,
        prompt_text=prompt,
        prompt_hash=prompt_hash,
        has_prompt=has_prompt,
        has_suggestion=has_suggestion,
        prompt_model=prompt_model,
        prompt_sampler=prompt_sampler,
        steps_from=steps_from,
        steps_to=steps_to,
        cfg_from=cfg_from,
        cfg_to=cfg_to,
        paths=tuple(paths),
        camera=camera,
        lens=lens,
        focal_from=focal_from,
        focal_to=focal_to,
        aperture_from=aperture_from,
        aperture_to=aperture_to,
        iso_from=iso_from,
        iso_to=iso_to,
        exposure_from=exposure_from,
        exposure_to=exposure_to,
        stack_series=stack,
        series_id=series,
        cluster_id=cluster,
        collection_id=collection,
        variant_group_id=variant_group,
    )


FilterDep = Annotated[ImageFilter, Depends(image_filter_query)]


def _check_order(image_filter: ImageFilter, order: SortOrder | None) -> None:
    if order is SortOrder.ALBUM and image_filter.collection_id is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "order 'album' needs an album (collection)"
        )


#: most ids ``/images/ids`` returns (a selection of all filtered images)
MAX_IDS = 100_000


@router.get("/images")
async def images(
    session: SessionDep,
    image_filter: FilterDep,
    order: SortOrder = SortOrder.TAKEN_DESC,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
    offset: Annotated[int, Query(ge=0)] = 0,
    count: bool = True,
) -> ImagePageOut:
    """Search the catalog: several tags (AND/OR, incl. sub-tags) plus metadata filters.

    ``exclude`` leaves out images carrying any of these tags.

    ``prompt`` searches the images' prompts (words, "phrases", ``or``, ``-word``).
    ``count=false`` leaves ``total`` out (``null``), e.g. for the next pages.
    """
    return await _image_page(session, image_filter, order, limit, offset, count)


@router.post("/images")
async def images_by_body(body: ImageSearchRequest, session: SessionDep) -> ImagePageOut:
    """Like ``GET /images`` with the filter in the body (long ``paths`` lists fit)."""
    return await _image_page(
        session, to_filter(body.filter), SortOrder(body.order), body.limit, body.offset, body.count
    )


async def _image_page(
    session: AsyncSession,
    image_filter: ImageFilter,
    order: SortOrder,
    limit: int,
    offset: int,
    count: bool,
) -> ImagePageOut:
    _check_order(image_filter, order)
    result = await search_images(
        session, image_filter, order=order, limit=limit, offset=offset, with_total=count
    )
    outs = await _images_out(session, result.images, result.tags)
    return ImagePageOut(
        total=result.total,
        total_size=result.total_size,
        unsized=result.unsized,
        offset=offset,
        images=list(outs.values()),
    )


@router.get("/images/semantic")
async def semantic_images(
    state: StateDep,
    session: SessionDep,
    image_filter: FilterDep,
    q: Annotated[str | None, Query(max_length=500)] = None,
    like: Annotated[int | None, Query(ge=1)] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = DEFAULT_LIMIT,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> SemanticPageOut:
    """Search the catalog by content, nearest first: a description (``q``) or an image.

    ``like`` searches the images whose content resembles catalog image ``like`` (its
    file's images are left out). A text is encoded by the semantic search's model
    (loaded on the first search); the filter restricts the images, only analysed ones
    are found.
    """
    return await _semantic_page(state, session, image_filter, q, like, limit, offset)


@router.post("/images/semantic")
async def semantic_images_by_body(
    body: SemanticSearchRequest, state: StateDep, session: SessionDep
) -> SemanticPageOut:
    """Like ``GET /images/semantic`` with the filter in the body (long ``paths`` lists fit)."""
    return await _semantic_page(
        state, session, to_filter(body.filter), body.q, body.like, body.limit, body.offset
    )


async def _semantic_page(
    state: AppState,
    session: AsyncSession,
    image_filter: ImageFilter,
    q: str | None,
    like: int | None,
    limit: int,
    offset: int,
) -> SemanticPageOut:
    search = state.search
    model = search.settings.model
    query = (q or "").strip()
    if bool(query) == (like is not None):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "give either a search text (q) or an image (like)",
        )
    candidates = await image_id_query(session, image_filter)
    source: CatalogImageOut | None = None
    if like is not None:
        image = await get_image(session, like)
        if image is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown image")
        source = (await _images_out(session, [image]))[image.id]
        vector = await image_vector(session, like, model)
        if candidates is not None:
            candidates = candidates.where(CatalogImage.path != image.path)
    else:
        vector = await _text_vector(search, query)
    found: list[tuple[CatalogImage, float]] = []
    total = 0
    if candidates is not None and vector is not None:
        found = await nearest_images(session, vector, model, candidates, limit=limit, offset=offset)
        total = await analysed_images(session, model, candidates)
    outs = await _images_out(session, [image for image, _ in found])
    return SemanticPageOut(
        query=query,
        source=source,
        indexed=vector is not None,
        total=total,
        offset=offset,
        images=list(outs.values()),
        analysed=await analysed_images(session, model),
        analysing=search.pending_analysis() is not None,
    )


async def _text_vector(search: SemanticSearch, query: str) -> list[float]:
    """Encode a search text or raise 503 (no ``clip`` extra, model not loadable)."""
    if not search.available:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, CLIP_MISSING)
    try:
        return await search.encode_text(query)
    except Exception as exc:  # download or load error of the model
        log.exception("semantic search: cannot load %s", search.settings.model)
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            f"Modell {search.settings.model} lässt sich nicht laden: {exc}",
        ) from exc


@router.get("/images/ids")
async def image_ids(
    session: SessionDep, image_filter: FilterDep, order: SortOrder | None = None
) -> ImageIdsOut:
    """Return the ids of *all* images matching the filter (e.g. to select them all).

    With ``order`` in the order ``GET /images`` shows them (a series in series order, an
    album in its own with ``album``), else by id.
    """
    return await _image_ids(session, image_filter, order)


@router.post("/images/ids")
async def image_ids_by_body(
    body: FilterIn, session: SessionDep, order: SortOrder | None = None
) -> ImageIdsOut:
    """Like ``GET /images/ids`` with the filter in the body (long ``paths`` lists fit)."""
    return await _image_ids(session, to_filter(body), order)


async def _image_ids(
    session: AsyncSession, image_filter: ImageFilter, order: SortOrder | None
) -> ImageIdsOut:
    _check_order(image_filter, order)
    ids = await matching_image_ids(session, image_filter, limit=MAX_IDS + 1, order=order)
    if len(ids) > MAX_IDS:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, f"more than {MAX_IDS} images: narrow the filter"
        )
    return ImageIdsOut(ids=ids)


async def _images_out(
    session: AsyncSession,
    images: Sequence[CatalogImage],
    tags: Mapping[int, ImageTags] | None = None,
) -> dict[int, CatalogImageOut]:
    """Convert ``images`` with their upscales, original and prompt (in order, by id)."""
    images = list(images)
    ids = [i.id for i in images]
    if tags is None:
        tags = await tags_of_images(session, ids)
    upscales = await upscales_by_image(session, images)
    originals = await originals_by_image(session, images)
    prompts = await prompt_ids_of_images(session, ids)
    targets = await suggestion_targets_of_images(session, ids)
    series = await series_of_images(session, ids)
    variant_groups = await variant_groups_of_images(session, ids)
    renamed = await old_names(session, ids)
    files = {i.id: Path(i.original_path or i.path) for i in images}
    variants = await asyncio.to_thread(variants_of, files.values())
    # the stored size of the image; asking a slow drive costs more than the whole query
    unknown = [i.path for i in images if i.file_size is None]
    paths = {Path(p) for p in (*unknown, *(i.companion_path for i in images)) if p}
    sizes = await asyncio.to_thread(file_sizes, paths)
    return {
        i.id: _image_out(
            i,
            tags.get(i.id, ImageTags()),
            upscales[i.id],
            prompts.get(i.id),
            originals.get(i.id),
            series.get(i.id),
            variants.get(files[i.id], ()),
            targets.get(i.id, ()),
            i.file_size if i.file_size is not None else sizes.get(Path(i.path)),
            sizes.get(Path(i.companion_path)) if i.companion_path else None,
            variant_groups.get(i.id),
            renamed.get(i.id),
        )
        for i in images
    }


@router.get("/images/by-id")
async def images_by_id(
    session: SessionDep,
    ids: Annotated[list[int], Query(max_length=1000)] = [],  # noqa: B006
) -> dict[int, CatalogImageOut]:
    """Return catalog images by id (to refresh loaded tiles in place, e.g. after upscaling)."""
    images = await session.scalars(select(CatalogImage).where(CatalogImage.id.in_(ids)))
    return await _images_out(session, list(images))


async def _tree(session: AsyncSession) -> list[TagOut]:
    return [TagOut(**asdict(node)) for node in await tag_tree(session)]


@contextmanager
def _tagging_errors() -> Generator[None]:
    """Translate tagging exceptions into HTTP errors."""
    try:
        yield
    except TagNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except TaggingError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc


@router.get("/tags")
async def tags(session: SessionDep) -> list[TagOut]:
    """Return the tag hierarchy with image counts."""
    return await _tree(session)


@router.post("/tags", status_code=status.HTTP_201_CREATED)
async def create_tag(body: TagCreate, session: SessionDep) -> list[TagOut]:
    """Create a YAMM tag (and missing parent levels); returns the updated tree."""
    with _tagging_errors():
        await ensure_tags(session, [body.path])
    return await _tree(session)


@router.patch("/tags/{tag_id}")
async def rename(tag_id: int, body: TagRename, session: SessionDep) -> list[TagOut]:
    """Rename a YAMM tag (409 if Darktable knows it or a sub-tag)."""
    with _tagging_errors():
        await rename_tag(session, tag_id, body.name)
    return await _tree(session)


@router.put("/tags/{tag_id}/synonyms")
async def synonyms(tag_id: int, body: TagSynonyms, session: SessionDep) -> list[TagOut]:
    """Replace the synonyms of a tag (422 if one belongs to another tag or names one)."""
    with _tagging_errors():
        await set_synonyms(session, tag_id, body.synonyms)
    return await _tree(session)


@router.post("/tags/{tag_id}/merge")
async def merge(tag_id: int, body: TagMerge, session: SessionDep) -> list[TagOut]:
    """Merge a tag into ``body.into``; its name becomes a synonym of that tag."""
    with _tagging_errors():
        await merge_tag(session, tag_id, body.into)
    return await _tree(session)


@router.delete("/tags/{tag_id}")
async def remove_tag(tag_id: int, session: SessionDep) -> list[TagOut]:
    """Delete a YAMM tag with its sub-tags and assignments."""
    with _tagging_errors():
        await delete_tag(session, tag_id)
    return await _tree(session)


@router.post("/tagging")
async def tagging(
    body: TaggingRequest, session: SessionDep, undo_group: UndoGroup = None
) -> TaggingResultOut:
    """Add and/or remove tags on several images at once (YAMM assignments only; undoable)."""
    before = await capture(session, body.image_ids)
    with _tagging_errors():
        if body.add:
            await assign_tags(session, body.image_ids, body.add)
        if body.remove:
            await unassign_tags(session, body.image_ids, body.remove)
        if not body.add and not body.remove:
            raise TaggingError("nothing to add or remove")
    after = await capture(session, body.image_ids)
    await record_changes(session, ACTION_TAGGING, before, after, undo_group)
    current = await tags_of_images(session, body.image_ids)
    return TaggingResultOut(
        images={
            i: ImageTagsOut(tags=t.all, user_tags=t.user, name_tags=t.names)
            for i in body.image_ids
            for t in [current.get(i, ImageTags())]
        },
        tags=await _tree(session),
    )


@router.post("/images/paste")
async def paste(
    body: MetadataPasteRequest, session: SessionDep, undo_group: UndoGroup = None
) -> PasteResultOut:
    """Paste copied rating, reject flag, color labels and/or tags onto images (undoable).

    Labels and tags are added, or with ``replace`` set to exactly the copied ones.
    """
    before = await capture(session, body.image_ids)
    with _tagging_errors():
        meta = await paste_metadata(
            session,
            body.image_ids,
            MetadataPaste(
                rating=body.rating,
                rejected=body.rejected,
                color_labels=None if body.color_labels is None else tuple(body.color_labels),
                tags=None if body.tags is None else tuple(body.tags),
                texts=body.texts,
                replace=body.replace,
            ),
        )
    await record_changes(
        session, ACTION_PASTE, before, await capture(session, list(meta)), undo_group
    )
    current = await tags_of_images(session, list(meta))
    return PasteResultOut(
        images={
            i: PastedImageOut(
                rating=m.rating,
                rejected=m.rejected,
                color_labels=m.color_labels,
                tags=current.get(i, ImageTags()).all,
                user_tags=current.get(i, ImageTags()).user,
                name_tags=current.get(i, ImageTags()).names,
                **m.texts,
            )
            for i, m in meta.items()
        },
        tags=await _tree(session),
    )


@router.get("/cameras")
async def cameras(session: SessionDep) -> CamerasOut:
    """Return the cameras and lenses with their image counts and the shot ranges."""
    found_cameras, found_lenses = await camera_counts(session)
    ranges = await shot_ranges(session)
    return CamerasOut(
        cameras=[CameraCountOut.model_validate(c, from_attributes=True) for c in found_cameras],
        lenses=[CameraCountOut.model_validate(c, from_attributes=True) for c in found_lenses],
        ranges=ShotRangesOut(
            **{
                name: ShotRangeOut(min=r.min, max=r.max) if r else None
                for name, r in ranges.items()
            }
        ),
    )


@router.get("/folders")
async def folders(session: SessionDep) -> list[FolderOut]:
    """Return the Darktable folders with image counts."""
    return [FolderOut(**asdict(f)) for f in await folder_counts(session)]


@router.get("/stats")
async def stats(state: StateDep, session: SessionDep) -> CatalogStatsOut:
    """Return catalog size and the time of the last sync."""
    s = await catalog_stats(session)
    unreachable = await unreachable_folders(session) if s.missing else []
    return CatalogStatsOut(
        images=s.images,
        tags=s.tags,
        last_synced=s.last_synced,
        darktable_library=str(state.settings.darktable.library),
        missing=s.missing,
        damaged=s.damaged,
        unreachable=[UnreachableFolderOut(path=u.path, images=u.images) for u in unreachable],
        in_container=in_container(),
        semantic_search=state.search.available,
        video=video_installed(),
        raw=raw_installed(),
    )


@router.get("/missing.txt", response_class=PlainTextResponse)
async def missing_list(session: SessionDep) -> str:
    """List the Darktable paths of missing images, one per line (to remove them there)."""
    rows = await session.scalars(
        select(CatalogImage.source_path)
        .where(CatalogImage.missing.is_(True))
        .distinct()
        .order_by(CatalogImage.source_path)
    )
    return "".join(f"{path}\n" for path in rows)


async def _catalog_file(
    session: AsyncSession, image_id: int
) -> tuple[Path, Path | None, float | None]:
    """Return the file of a catalog image, its companion (RAW+JPEG) and poster or raise 404.

    The poster is the second of a video's poster frame chosen by hand.
    """
    image = await get_image(session, image_id)
    if image is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown image")
    path = Path(image.path)
    if not await asyncio.to_thread(path.is_file):
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"file missing: {path}")
    companion = Path(image.companion_path) if image.companion_path else None
    if companion is not None and not await asyncio.to_thread(companion.is_file):
        companion = None  # the RAW file's preview stands in
    return path, companion, image.poster_time


@router.get("/images/{image_id}/similar")
async def similar_images(
    image_id: int,
    session: SessionDep,
    max_distance: Annotated[float, Query(ge=0.0, le=1.0)] = DEFAULT_SIMILAR_DISTANCE,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
    rejected: bool = False,
    rejected_only: bool = False,
) -> SimilarPageOut:
    """Return visually similar catalog images (stored CNN embeddings, cosine distance).

    ``indexed`` is false while the image has not been analysed by a duplicate scan.
    Rejected images follow ``rejected`` / ``rejected_only`` like the catalog filter.
    """
    found = await similar_catalog_images(
        session,
        image_id,
        max_distance=max_distance,
        limit=limit,
        rejected=rejected,
        rejected_only=rejected_only,
    )
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown image")
    images = [found.source, *(image for image, _ in found.matches)]
    outs = await _images_out(session, images)

    def out(image: CatalogImage, distance: float | None = None) -> CatalogImageOut:
        result = outs[image.id].model_copy()
        result.distance = distance
        return result

    return SimilarPageOut(
        source=out(found.source),
        indexed=found.indexed,
        max_distance=max_distance,
        images=[out(image, distance) for image, distance in found.matches],
    )


@router.get("/images/{image_id}/thumbnail")
async def catalog_thumbnail(
    request: Request,
    image_id: int,
    state: StateDep,
    session: SessionDep,
    size: Annotated[int, Query(ge=32, le=1024)] = 256,
) -> Response:
    """Return a cached WEBP thumbnail of a catalog image.

    Decoding a file for a new thumbnail stores whether it is damaged (see maintenance).
    """
    path, companion, poster = await _catalog_file(session, image_id)
    cache, database = state.settings.cache_dir, state.catalog.database
    try:
        thumb = await asyncio.to_thread(
            image_thumbnail, path, cache, database, image_id, size, companion, poster
        )
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        error = f"{type(exc).__name__}: {exc}"
        await mark_damage(session, {str(path): FileDamage(DAMAGE_UNREADABLE, error)})
        await session.commit()
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, str(exc)) from exc
    if thumb.created:
        if await mark_damage(session, {str(path): FileDamage.decoded(thumb.truncated)}):
            await session.commit()
    return cached_file(request, thumb.path, "image/webp")


@router.get("/images/{image_id}/file")
async def catalog_file(
    request: Request,
    image_id: int,
    state: StateDep,
    session: SessionDep,
    display: bool = False,
    raw: bool = False,
) -> Response:
    """Return the file of a catalog image; ``display``: what browsers can show of it.

    That is a WEBP copy of a PSD, TIFF or RAW image, or the JPEG of a RAW+JPEG pair as it
    is; with ``raw`` a pair shows the RAW file's own preview instead of its JPEG.
    """
    path, companion, _ = await _catalog_file(session, image_id)
    if display and companion is not None and not raw:
        return AbortableFileResponse(companion)
    if not display or not needs_rendering(path):
        return AbortableFileResponse(path)
    cache, database = state.settings.cache_dir, state.catalog.database
    try:
        copy = await asyncio.to_thread(
            image_thumbnail, path, cache, database, image_id, DISPLAY_SIZE
        )
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, str(exc)) from exc
    return cached_file(request, copy.path, "image/webp")
