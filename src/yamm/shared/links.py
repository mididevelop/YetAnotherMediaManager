"""Where a YAMM app reaches another one (for links between the frontends).

The browser builds the address from the current host name and the other app's port, so
links work whether the UI was opened via ``localhost``, ``127.0.0.1`` or a LAN name; an
explicit URL in the config overrides that.
"""

from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel


@dataclass(frozen=True, slots=True)
class AppLink:
    """Address of another YAMM app: an explicit ``url`` or the ``port`` on this host."""

    port: int
    url: str | None = None

    @classmethod
    def from_config(
        cls, config: dict[str, Any], section: str, default_port: int, url_key: str, own: str
    ) -> AppLink:
        """Read ``<own> url_key`` (explicit URL) and the port of ``<section>``."""
        url = config.get(own, {}).get(url_key)
        port = int(config.get(section, {}).get("Port", default_port))
        return cls(port=port, url=str(url).rstrip("/") if url else None)


class AppLinkOut(BaseModel):
    """API form of :class:`AppLink`: ``url`` if configured, else ``port`` on this host."""

    port: int
    url: str | None = None

    @classmethod
    def of(cls, link: AppLink) -> AppLinkOut:
        """Convert an :class:`AppLink`."""
        return cls(port=link.port, url=link.url)
