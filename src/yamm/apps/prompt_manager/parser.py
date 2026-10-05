"""Parsers turning raw prompt sources into :class:`Prompt` objects.

Supported layouts:

* ``*.info.json``: ``{"meta": {"w", "h", ...}, "info": {"prompt", "negativePrompt",
  "seed", "guidanceScale", ...}}``
* flat export: ``{"prompt", "negativePrompt", "seed", "cfgScale", "resolution": "WxH", ...}``
  (values are often strings)
"""

import json
from pathlib import Path
from typing import Any

from yamm.apps.prompt_manager.models import Prompt

_KNOWN_KEYS = frozenset(
    {"prompt", "negativePrompt", "seed", "guidanceScale", "cfgScale", "resolution"}
)


def _to_int(value: Any) -> int | None:
    """Convert ``value`` to ``int``; empty or invalid values become ``None``."""
    try:
        return int(value)
    except TypeError, ValueError:
        return None


def _to_float(value: Any) -> float | None:
    """Convert ``value`` to ``float``; empty or invalid values become ``None``."""
    try:
        return float(value)
    except TypeError, ValueError:
        return None


def _parse_resolution(value: Any) -> tuple[int | None, int | None]:
    """Split a ``"WxH"`` string into width and height."""
    if not isinstance(value, str) or "x" not in value:
        return None, None
    w, _, h = value.partition("x")
    return _to_int(w), _to_int(h)


def parse_prompt_dict(data: dict[str, Any], source: Path | None = None) -> Prompt:
    """Build a :class:`Prompt` from either supported JSON layout."""
    if "info" in data:
        fields: dict[str, Any] = data["info"]
        meta: dict[str, Any] = data.get("meta", {})
        width, height = _to_int(meta.get("w")), _to_int(meta.get("h"))
    else:
        fields = data
        width, height = _parse_resolution(data.get("resolution"))

    return Prompt(
        text=fields.get("prompt", ""),
        negative=fields.get("negativePrompt") or None,
        seed=_to_int(fields.get("seed")),
        guidance_scale=_to_float(fields.get("guidanceScale", fields.get("cfgScale"))),
        width=width,
        height=height,
        source=source,
        extra={k: v for k, v in fields.items() if k not in _KNOWN_KEYS},
    )


def load_prompt_file(path: Path) -> Prompt:
    """Read and parse a single prompt JSON file."""
    with path.open(encoding="utf-8") as fh:
        return parse_prompt_dict(json.load(fh), source=path)
