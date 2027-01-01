# The router factory's dependency aliases (``Annotated[..., Depends(arg)]``) use its own
# arguments, so they cannot be module-level type aliases; FastAPI resolves them at runtime.
# pyright: reportInvalidTypeForm=false
"""Reusable FastAPI router for browsing media below configured roots.

Endpoints (mounted under the app's ``/api`` prefix): ``/dirs`` (folder picker),
``/images`` (files of one folder), ``/exif`` (capture date, camera and exposure of one
image), ``/thumbnail`` (cached WEBP) and ``/image`` (original, or a display copy of a PSD,
TIFF or RAW image). RAW files are listed only with ``MediaSettings.raw``.
"""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from PIL import UnidentifiedImageError
from pydantic import BaseModel

from yamm.shared.cached_files import cached_file
from yamm.shared.exif import read_exif
from yamm.shared.file_response import AbortableFileResponse
from yamm.shared.files import is_media, needs_rendering
from yamm.shared.media import (
    FileInfo,
    PathNotAllowedError,
    describe_dir,
    file_info,
    list_dirs,
    list_images,
    resolve_allowed,
    resolve_image,
)
from yamm.shared.thumbnails import DISPLAY_SIZE, get_thumbnail


@dataclass(frozen=True, slots=True)
class MediaSettings:
    """Folders a media app may access and where it caches thumbnails.

    ``file_dirs`` are further folders (exact paths, e.g. the catalog's Darktable folders)
    whose *files* may be served, without being listed or browsable like ``roots``.
    """

    roots: tuple[Path, ...]
    cache_dir: Path
    file_dirs: frozenset[str] = frozenset()
    #: camera RAW files are media (the catalog has ``raw`` and the extra is installed)
    raw: bool = False


class DirOut(BaseModel):
    """A folder in the picker."""

    path: str
    name: str
    image_count: int
    has_children: bool


class FileOut(BaseModel):
    """An image file shown in the UI."""

    path: str
    name: str
    size: int
    width: int | None
    height: int | None
    modified: datetime

    @classmethod
    def of(cls, info: FileInfo) -> FileOut:
        """Convert a :class:`FileInfo`."""
        return cls(
            path=str(info.path),
            name=info.path.name,
            size=info.size,
            width=info.width,
            height=info.height,
            modified=info.modified,
        )


class ExifOut(BaseModel):
    """The most important EXIF data of an image (``None``: not in the file)."""

    taken_at: datetime | None
    camera_maker: str | None
    camera_model: str | None
    lens: str | None
    exposure_time: float | None
    aperture: float | None
    iso: int | None
    focal_length: float | None


def allowed_path(media: MediaSettings, raw: str, *, image: bool = False) -> Path:
    """Resolve a client-supplied path below the roots or raise the matching HTTP error."""
    try:
        if image:
            return resolve_image(raw, media.roots, raw=media.raw)
        return resolve_allowed(raw, media.roots)
    except PathNotAllowedError as exc:
        candidate = Path(raw)
        # exact folder match on the unresolved path: "..", "~" or relative paths never match
        if image and candidate.is_absolute() and str(candidate.parent) in media.file_dirs:
            if candidate.is_file() and is_media(candidate, raw=media.raw):
                return candidate
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"no image file: {raw}") from exc
        raise HTTPException(status.HTTP_403_FORBIDDEN, str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc


def create_media_router(get_media: Callable[..., MediaSettings]) -> APIRouter:
    """Build the media router; ``get_media`` is a FastAPI dependency returning settings."""
    router = APIRouter()
    MediaDep = Annotated[MediaSettings, Depends(get_media)]

    @router.get("/dirs")
    async def dirs(media: MediaDep, path: str | None = None) -> list[DirOut]:
        """List the roots (no ``path``) or the subfolders of ``path``."""
        if path is None:
            roots = [r.expanduser().resolve() for r in media.roots]
            entries = await asyncio.to_thread(
                lambda: [describe_dir(r, str(r), raw=media.raw) for r in roots if r.is_dir()]
            )
        else:
            folder = allowed_path(media, path)
            if not folder.is_dir():
                raise HTTPException(status.HTTP_404_NOT_FOUND, f"no directory: {folder}")
            entries = await asyncio.to_thread(lambda: list_dirs(folder, raw=media.raw))
        return [
            DirOut(
                path=str(e.path),
                name=e.name,
                image_count=e.image_count,
                has_children=e.has_children,
            )
            for e in entries
        ]

    @router.get("/images")
    async def images(media: MediaDep, path: str) -> list[FileOut]:
        """List the images directly inside a folder."""
        folder = allowed_path(media, path)
        if not folder.is_dir():
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"no directory: {folder}")
        infos = await asyncio.to_thread(
            lambda: [file_info(p) for p in list_images(folder, raw=media.raw)]
        )
        return [FileOut.of(i) for i in infos]

    @router.get("/exif")
    async def exif(media: MediaDep, path: str) -> ExifOut:
        """Capture date, camera, lens and exposure of one image (all ``None`` without EXIF)."""
        info = await asyncio.to_thread(read_exif, allowed_path(media, path, image=True))
        return ExifOut(
            taken_at=info.taken_at,
            camera_maker=info.camera_maker,
            camera_model=info.camera_model,
            lens=info.lens,
            exposure_time=info.exposure_time,
            aperture=info.aperture,
            iso=info.iso,
            focal_length=info.focal_length,
        )

    @router.get("/thumbnail")
    def thumbnail(
        request: Request,
        media: MediaDep,
        path: str,
        size: Annotated[int, Query(ge=32, le=1024)] = 256,
    ) -> Response:
        """Return a cached WEBP thumbnail (sync: runs in FastAPI's thread pool)."""
        image = allowed_path(media, path, image=True)
        try:
            thumb = get_thumbnail(image, media.cache_dir, (size, size))
        except (UnidentifiedImageError, OSError) as exc:
            raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, str(exc)) from exc
        return cached_file(request, thumb, "image/webp")

    @router.get("/image")
    def image(request: Request, media: MediaDep, path: str, display: bool = False) -> Response:
        """Return the original file; ``display``: a WEBP copy of a PSD or TIFF image.

        Browsers cannot show PSD and TIFF files; the display copy is cached like a
        thumbnail (sync: runs in FastAPI's thread pool).
        """
        file = allowed_path(media, path, image=True)
        if not display or not needs_rendering(file):
            return AbortableFileResponse(file)
        try:
            copy = get_thumbnail(file, media.cache_dir, (DISPLAY_SIZE, DISPLAY_SIZE))
        except (UnidentifiedImageError, OSError) as exc:
            raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, str(exc)) from exc
        return cached_file(request, copy, "image/webp")

    return router
