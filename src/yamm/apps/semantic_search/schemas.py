"""Pydantic schemas of the semantic search's API."""

from pydantic import BaseModel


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
