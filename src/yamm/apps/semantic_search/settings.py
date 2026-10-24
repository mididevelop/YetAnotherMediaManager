"""Settings of the semantic search, built from the ``<Search>`` config section."""

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Self

from yamm.apps.semantic_search.encoder import DEFAULT_MODEL
from yamm.shared.config import PROJECT_ROOT, as_bool, resolve_path

#: model weights without ``CacheDir`` (relative to the config base)
DEFAULT_MODEL_DIR = Path("var/cache/huggingface")


@dataclass(frozen=True, slots=True)
class SearchSettings:
    """Model and analysis of the semantic search."""

    #: Hugging Face model id (768 features)
    model: str = DEFAULT_MODEL
    #: where the model weights are downloaded to
    model_dir: Path = PROJECT_ROOT / DEFAULT_MODEL_DIR
    #: analyse new catalog images after each import (needs the ``clip`` extra; on only
    #: when built from the config)
    auto_analyse: bool = False
    #: images encoded together (more: a little faster, more memory)
    batch_size: int = 16

    @classmethod
    def from_config(cls, config: dict[str, Any]) -> Self:
        """Build settings from the ``<Search>`` section.

        Keys: ``Model``, ``ModelDir`` (default ``<CacheDir>/huggingface``),
        ``AutoAnalyse`` (default on) and ``BatchSize``.
        """
        defaults = cls()
        section: dict[str, Any] = config.get("Search", {})
        cache_dir = config.get("CacheDir")
        if model_dir := section.get("ModelDir"):
            directory = resolve_path(config, model_dir)
        elif cache_dir:
            directory = resolve_path(config, cache_dir) / "huggingface"
        else:
            directory = resolve_path(config, DEFAULT_MODEL_DIR)
        return cls(
            model=str(section.get("Model", defaults.model)),
            model_dir=directory,
            auto_analyse=as_bool(section.get("AutoAnalyse"), default=True),
            batch_size=max(1, int(section.get("BatchSize", defaults.batch_size))),
        )
