"""Taking back changes to catalog images (``/api/catalog/undo``)."""

from datetime import datetime

from pydantic import BaseModel


class UndoEntryOut(BaseModel):
    """A change that can be (or was) taken back."""

    id: int
    created_at: datetime
    #: ``edit``, ``tagging``, ``paste`` or ``remove``
    action: str
    label: str
    images: int
    undone_at: datetime | None
    #: images restored and skipped when it was taken back
    restored: int | None
    skipped: int | None


class UndoResultOut(BaseModel):
    """What taking a change back did."""

    id: int
    action: str
    restored: int
    #: images left alone: changed again since (or their path is in the catalog again)
    skipped: int
    image_ids: list[int]
