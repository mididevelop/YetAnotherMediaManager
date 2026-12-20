# The dependency aliases (``Annotated[..., Depends(arg)]``) are built from the host's
# arguments at runtime (``SearchDeps``), so they are no static type aliases.
# pyright: reportInvalidTypeForm=false
"""Tag suggestions for selected images, together or each image on its own."""

from collections.abc import Sequence

from fastapi import APIRouter

from yamm.apps.semantic_search.analysis import SemanticSearch
from yamm.apps.semantic_search.routes.deps import SearchDeps
from yamm.apps.semantic_search.schemas import (
    ImageTagSuggestionsIn,
    ImageTagSuggestionsOut,
    TagSuggestionOut,
    TagSuggestionsIn,
    TagSuggestionsOut,
)
from yamm.apps.semantic_search.tag_suggestions import (
    TagSuggestion,
    TextEncoder,
    suggest_tags,
    suggest_tags_per_image,
)
from yamm.shared.logging import get_logger

log = get_logger(__name__)


def add_tag_routes(router: APIRouter, deps: SearchDeps) -> None:
    """Add the routes suggesting tags (similar images, content, model, file names)."""
    session_dep = deps.session
    search_dep = deps.search
    model_dep = deps.model
    names_dep = deps.names

    @router.post("/tag-suggestions")
    async def tag_suggestions(
        body: TagSuggestionsIn,
        session: session_dep,
        search: search_dep,
        model: model_dep,
        names: names_dep,
    ) -> TagSuggestionsOut:
        """Suggest tags for catalog images: from similar tagged images and the content.

        Without the model (no ``clip`` extra, not loadable) only similar images count.
        """
        found = await suggest_tags(
            session,
            body.image_ids,
            search.settings.model,
            _tag_encoder(search),
            proposals=model,
            file_names=names,
        )
        return TagSuggestionsOut(
            suggestions=[_suggestion_out(t) for t in found.tags],
            images=found.images,
            analysed=found.analysed,
            content=found.content,
        )

    @router.post("/tag-suggestions/per-image")
    async def tag_suggestions_per_image(
        body: ImageTagSuggestionsIn,
        session: session_dep,
        search: search_dep,
        model: model_dep,
        names: names_dep,
    ) -> ImageTagSuggestionsOut:
        """Suggest tags for each image on its own (tagging many images at once).

        Images not analysed for the search by content are left out of the answer.
        """
        found = await suggest_tags_per_image(
            session,
            body.image_ids,
            search.settings.model,
            _tag_encoder(search),
            proposals=model,
            file_names=names,
        )
        return ImageTagSuggestionsOut(
            images={i: [_suggestion_out(t) for t in tags] for i, tags in found.images.items()},
            content=found.content,
        )


def _suggestion_out(suggestion: TagSuggestion) -> TagSuggestionOut:
    return TagSuggestionOut(
        id=suggestion.id,
        path=suggestion.path,
        similar=suggestion.similar,
        content=suggestion.content,
        vlm=suggestion.vlm,
        prompt=suggestion.prompt,
        file=suggestion.file,
    )


def _tag_encoder(search: SemanticSearch) -> TextEncoder | None:
    """Encode tag names with the search's model; ``None`` without it, on errors."""
    if not search.available:
        return None

    async def encode(texts: Sequence[str]) -> list[list[float]] | None:
        try:
            return await search.encode_texts(texts)
        except Exception:  # download or load error of the model
            log.exception("tag suggestions: cannot load %s", search.settings.model)
            return None

    return encode
