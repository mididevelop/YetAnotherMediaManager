"""The host's dependencies of the ``/api/search`` endpoints, as parameter types."""

from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from yamm.apps.semantic_search.analysis import SemanticSearch

type SessionGetter = Callable[..., AsyncIterator[AsyncSession]]

#: refusal of the vision-language model's results in a catalog type without it
MODEL_NOT_OFFERED = "the catalog does not offer the vision-language model (catalog type)"


@dataclass(frozen=True)
class SearchDeps:
    """``Annotated[..., Depends(...)]`` types of the host's dependencies.

    ``session`` is a catalog session, ``search`` the semantic search, ``model`` whether
    the catalog offers the vision-language model and ``names`` whether its file names
    hold names (tags are suggested from them too).
    """

    session: object
    search: object
    model: object
    names: object

    @classmethod
    def of(
        cls,
        get_session: SessionGetter,
        get_search: Callable[..., SemanticSearch],
        model_offered: Callable[..., bool],
        names_offered: Callable[..., bool],
    ) -> SearchDeps:
        """Wrap the host's dependency functions."""
        return cls(
            session=Annotated[AsyncSession, Depends(get_session, scope="function")],
            search=Annotated[SemanticSearch, Depends(get_search)],
            model=Annotated[bool, Depends(model_offered)],
            names=Annotated[bool, Depends(names_offered)],
        )
