"""Optional password protection of the server (HTTP Basic authentication).

With ``<ThumbnailViewer> Password`` set, every request needs the user (``User``,
default ``yamm``) and that password; the browser asks once and sends them with every
request (UI, API, images). ``/api/health`` stays open for container health checks.
Without HTTPS the password crosses the network readable: it keeps guests in the home
network out, not someone recording its traffic.
"""

import base64
import binascii
import secrets
from collections.abc import Awaitable, Callable

from fastapi import Request, Response

from yamm.shared.logging import get_logger

log = get_logger(__name__)

#: paths answered without a password (the container's health check)
OPEN_PATHS = frozenset({"/api/health"})
REALM = "YAMM"

type CallNext = Callable[[Request], Awaitable[Response]]


def credentials_ok(header: str | None, user: str, password: str) -> bool:
    """Whether an ``Authorization: Basic …`` header carries ``user`` and ``password``."""
    if not header:
        return False
    scheme, _, encoded = header.partition(" ")
    if scheme.lower() != "basic":
        return False
    try:
        given = base64.b64decode(encoded.strip(), validate=True).decode("utf-8")
    except binascii.Error, UnicodeDecodeError:
        return False
    given_user, _, given_password = given.partition(":")
    # compare both, always: the time must not tell which part was wrong
    user_ok = secrets.compare_digest(given_user.encode(), user.encode())
    password_ok = secrets.compare_digest(given_password.encode(), password.encode())
    return user_ok and password_ok


def basic_auth(user: str, password: str) -> Callable[[Request, CallNext], Awaitable[Response]]:
    """Return an HTTP middleware that asks for ``user`` and ``password``."""

    async def middleware(request: Request, call_next: CallNext) -> Response:
        if request.url.path in OPEN_PATHS or credentials_ok(
            request.headers.get("authorization"), user, password
        ):
            return await call_next(request)
        if request.headers.get("authorization"):
            log.warning(
                "wrong user or password from %s", request.client.host if request.client else "?"
            )
        return Response(
            "Anmeldung erforderlich",
            status_code=401,
            headers={"WWW-Authenticate": f'Basic realm="{REALM}", charset="UTF-8"'},
            media_type="text/plain; charset=utf-8",
        )

    return middleware
