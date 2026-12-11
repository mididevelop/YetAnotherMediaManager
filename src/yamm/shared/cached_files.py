"""Serve cached files (thumbnails, display copies) so browsers always show the current one.

A cached thumbnail keeps its address while its content may change: the image is edited in
place, or the thumbnail is drawn again (e.g. turned upright) and keeps the image's
modification time. Browsers therefore get ``Cache-Control: no-cache`` and an ``ETag`` of
inode, change time (``ctime``), modification time and size. The modification time alone
does not tell a redrawn thumbnail apart, as drawing copies the image's onto it; the
change time is set by the system to the moment of drawing (``utime``, ``tmp.replace``)
and cannot be set back, and the inode is new as well (a dropped thumbnail's number may
come back, its change time does not). A browser asks again with ``If-None-Match`` and
gets an empty ``304 Not Modified`` while nothing changed.
"""

import os
from pathlib import Path

from fastapi import Request, Response
from fastapi.responses import FileResponse

#: browsers keep the file but ask before each use (answered by 304 while unchanged)
CACHE_CONTROL = "no-cache"


def file_etag(stat: os.stat_result) -> str:
    """Return a strong ETag of a file from its inode, change and modification time, size."""
    return f'"{stat.st_ino:x}-{stat.st_ctime_ns:x}-{stat.st_mtime_ns:x}-{stat.st_size:x}"'


def etag_matches(if_none_match: str | None, etag: str) -> bool:
    """Whether an ``If-None-Match`` header names ``etag`` (weak comparison, or ``*``)."""
    if not if_none_match:
        return False
    tags = {tag.strip().removeprefix("W/") for tag in if_none_match.split(",")}
    return "*" in tags or etag in tags


def cached_file(request: Request, path: Path, media_type: str) -> Response:
    """Return ``path`` with its ETag, or ``304 Not Modified`` if the browser has it.

    The response reads the file itself: if it is replaced in between, the browser gets
    the new content under the old ETag and fetches it again on its next question.
    """
    etag = file_etag(path.stat())
    headers = {"Cache-Control": CACHE_CONTROL, "ETag": etag}
    if etag_matches(request.headers.get("if-none-match"), etag):
        return Response(status_code=304, headers=headers)
    return FileResponse(path, media_type=media_type, headers=headers)
