"""Send files that may be large (videos, archives) only as long as somebody listens.

Browsers ask for a video with open ranges and hang up when the user seeks or closes it.
Uvicorn then silently drops what is sent, and Starlette's ``FileResponse`` does not notice:
it reads the file to its end for nobody, gigabytes per abandoned request.
"""

import asyncio

from anyio import CancelScope
from starlette.background import BackgroundTask
from starlette.responses import FileResponse
from starlette.types import Receive, Scope, Send


async def _cancel_on_disconnect(receive: Receive, sending: CancelScope) -> None:
    """Cancel ``sending`` once the client hung up."""
    while (await receive())["type"] != "http.disconnect":
        pass
    sending.cancel()


class AbortableFileResponse(FileResponse):
    """A ``FileResponse`` that stops reading the file when the client disconnects.

    A background task runs in both cases, as it does for ``FileResponse``.
    """

    background: BackgroundTask | None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Send the file, or the part of it that is asked for, until the client is gone."""
        if scope["type"] != "http":
            await super().__call__(scope, receive, send)
            return
        # run here instead: inside the cancelled scope it would be skipped
        background = self.background
        self.background = None
        with CancelScope() as sending:
            watcher = asyncio.create_task(_cancel_on_disconnect(receive, sending))
            try:
                await super().__call__(scope, receive, send)
            finally:
                watcher.cancel()
        if background is not None:
            await background()
