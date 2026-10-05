"""Domain models for prompts."""

from dataclasses import dataclass, field
from pathlib import Path


@dataclass(slots=True)
class Prompt:
    """A generation prompt with optional sampling parameters."""

    text: str
    negative: str | None = None
    seed: int | None = None
    guidance_scale: float | None = None
    width: int | None = None
    height: int | None = None
    source: Path | None = None
    extra: dict[str, object] = field(default_factory=dict)
