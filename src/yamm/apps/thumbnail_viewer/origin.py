"""Refuse changing requests that another web site sends through the user's browser (CSRF).

A page on any site can make the browser send a form ``POST`` to ``http://127.0.0.1:8001``
without asking; the browser even adds the stored Basic credentials. Requests with a JSON
body are safe already (the browser asks first, YAMM allows no other origin), requests
without a body are not: e.g. ``POST /api/catalog/images/remove-missing``.

Every request that may change something (not ``GET``, ``HEAD`` or ``OPTIONS``) therefore
has to come from YAMM's own page:

* ``Sec-Fetch-Site`` (sent by current browsers to ``https`` and ``localhost``) must be
  ``same-origin`` or ``none`` (typed by the user, e.g. a bookmark);
* without it (plain ``http`` in the home network) an ``Origin`` header must name the host
  the request went to;
* a request with neither header comes from no browser (CLI, scripts, tests) and passes.
"""

from collections.abc import Awaitable, Callable, Mapping
from urllib.parse import urlsplit

from fastapi import Request, Response

from yamm.shared.logging import get_logger

log = get_logger(__name__)

#: methods that change nothing and need no check
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
#: ``Sec-Fetch-Site`` values of requests made by YAMM's own page (or typed by the user)
OWN_SITES = frozenset({"same-origin", "none"})

type CallNext = Callable[[Request], Awaitable[Response]]


def own_origin(method: str, headers: Mapping[str, str]) -> bool:
    """Whether a request with ``method`` and ``headers`` may pass the origin check.

    ``headers`` is a mapping with lower-case keys (e.g. Starlette's ``Headers``).
    """
    if method.upper() in SAFE_METHODS:
        return True
    site = headers.get("sec-fetch-site")
    if site is not None:
        return site.lower() in OWN_SITES
    origin = headers.get("origin")
    if origin is None:
        return True  # no browser
    host = headers.get("host")
    if not host or origin == "null":
        return False
    return urlsplit(origin).netloc.lower() == host.lower()


async def same_origin_only(request: Request, call_next: CallNext) -> Response:
    """HTTP middleware: answer 403 to a changing request coming from another site."""
    if own_origin(request.method, request.headers):
        return await call_next(request)
    log.warning(
        "refused %s %s from another site (origin %s, Sec-Fetch-Site %s)",
        request.method,
        request.url.path,
        request.headers.get("origin", "-"),
        request.headers.get("sec-fetch-site", "-"),
    )
    return Response(
        "Anfrage einer fremden Seite abgelehnt",
        status_code=403,
        media_type="text/plain; charset=utf-8",
    )
