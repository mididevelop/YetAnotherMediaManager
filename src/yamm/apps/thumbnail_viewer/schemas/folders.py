"""Folders: import, watched folders and the file manager of the folder view."""

from datetime import datetime

from pydantic import BaseModel, Field

from yamm.apps.thumbnail_viewer.schemas.jobs import JobOut


class FolderOut(BaseModel):
    """A Darktable folder with its image count."""

    folder: str
    images: int


class UnreachableFolderOut(BaseModel):
    """A folder that does not exist although catalog images lie below it."""

    path: str
    images: int


class FolderImportRequest(BaseModel):
    """A folder below the media roots to add to the catalog."""

    folder: str
    recursive: bool = True


class WatchFolderIn(BaseModel):
    """A folder below the media roots to watch for new images."""

    folder: str
    recursive: bool = True


class WatchFolderOut(BaseModel):
    """A watched folder and the outcome of its last check."""

    id: int
    path: str
    recursive: bool
    checked_at: datetime | None
    #: new images the last check found (imported right after it)
    found: int
    #: why the last check failed (e.g. folder not reachable)
    error: str | None


class WatchStateOut(BaseModel):
    """Watched folders, minutes between checks (0: on demand only), newest watch import."""

    interval_minutes: int
    folders: list[WatchFolderOut]
    job: JobOut | None
    #: newest hotfolder run (archives unpacked, images sorted, problems)
    hotfolder_job: JobOut | None = None


class FolderCreate(BaseModel):
    """A new folder ``name`` inside ``parent`` (file manager of the folder view)."""

    parent: str
    name: str = Field(min_length=1, max_length=255)


class CreatedFolderOut(BaseModel):
    """A folder created by the file manager."""

    path: str


class FolderDeleteRequest(BaseModel):
    """Delete ``folder`` with everything in it (into the trash folder)."""

    folder: str


class FolderRemoveRequest(BaseModel):
    """Remove the catalog images below ``folder`` from the catalog (files stay)."""

    folder: str = Field(min_length=1)


class FolderRemoveOut(BaseModel):
    """Catalog images below a folder and its watched folders, to remove or removed."""

    folder: str
    #: catalog images below the folder (sub-folders included)
    images: int
    #: watched folders at or below it (no longer watched afterwards)
    watches: int


class FolderDeletePreviewOut(BaseModel):
    """What deleting a folder would take along."""

    folder: str
    #: catalog images below the folder (sub-folders included)
    images: int
    #: files on disk below it (any kind) and their bytes
    files: int
    size: int
    #: sub-folders at any depth
    folders: int
    trash_dir: str


class MoveRequest(BaseModel):
    """Move ``sources`` into the folder ``target``, or rename one folder to ``name``."""

    sources: list[str] = Field(max_length=10_000)
    target: str | None = None
    name: str | None = Field(default=None, max_length=255)


class MovePreviewItem(BaseModel):
    """Where one source goes and what the catalog takes along."""

    source: str
    target: str
    #: an image file (moves with its ``sidecars``) rather than a folder
    file: bool
    sidecars: list[str]
    #: catalog images and prompts whose paths move
    images: int
    prompts: int


class MovePreviewOut(BaseModel):
    """The moves a request would make."""

    moves: list[MovePreviewItem]


class SplitRequest(BaseModel):
    """Split the numbered folders (``NN_name``) of ``parent`` at ``limit`` images each."""

    parent: str
    limit: int = Field(default=2500, ge=1, le=1_000_000)
    #: name part of new folders (default: the most common one)
    name: str | None = Field(default=None, max_length=200)
    #: numbered folder left out (new images arrive there)
    hotfolder: str | None = None
    #: delete the folders left without images (if nothing else is in them)
    delete_empty: bool = False


class SplitFolderOut(BaseModel):
    """A numbered folder before and after the split."""

    path: str
    before: int
    after: int
    #: created by the split
    new: bool
    #: other files that stay in it (keep an emptied folder from being deleted)
    others: int


class SplitPreviewOut(BaseModel):
    """What a split would do; nothing changes."""

    name: str
    limit: int
    #: every numbered folder (choices for the hotfolder)
    numbered: list[str]
    folders: list[SplitFolderOut]
    #: image files and groups (an image with its variants and sidecars) moved
    images: int
    groups: int
