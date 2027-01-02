"""Settings of the image captioner, built from the ``<Captions>`` config section."""

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Self

from yamm.apps.upscaler.remote import AgentClient
from yamm.apps.upscaler.settings import UpscalerSettings
from yamm.shared.config import PROJECT_ROOT, as_bool, resolve_path

#: Hugging Face id: 2B parameters, multilingual, about 20 s per image on a laptop CPU
DEFAULT_MODEL = "Qwen/Qwen3-VL-2B-Instruct"
#: model weights without ``ModelDir`` or ``CacheDir`` (relative to the config base)
DEFAULT_MODEL_DIR = Path("var/cache/huggingface")
LANGUAGES = ("de", "en")
#: where the model runs: on this CPU, or on the upscale agent's GPU when it can
BACKENDS = ("local", "agent")


@dataclass(frozen=True, slots=True)
class CaptionSettings:
    """Model and output of the image captioner."""

    #: Hugging Face id of a chat model that takes images (``image-text-to-text``)
    model: str = DEFAULT_MODEL
    #: where the model weights are downloaded to (shared with the semantic search)
    model_dir: Path = PROJECT_ROOT / DEFAULT_MODEL_DIR
    #: language of titles and descriptions (``de`` or ``en``)
    language: str = "de"
    #: longest image side handed to the model (more: more detail, much slower)
    image_size: int = 448
    #: tokens generated at most per image
    max_tokens: int = 160
    #: tokens generated at most when a prompt is rewritten for another generator
    rewrite_tokens: int = 320
    #: answers written per converted prompt; the best fitting is kept (each one costs a call)
    convert_candidates: int = 1
    #: show the model the image when converting a prompt (off: the probe of 2026-12-19
    #: found no gain at twice the time, ``specs/prompt-konvertierung.md``)
    convert_with_image: bool = False
    #: well-rated keyword prompts of the catalog shown as style examples for SDXL (0: none;
    #: off until a probe can show a gain, ``specs/prompt-konvertierung.md`` 6.3)
    convert_examples: int = 0
    #: torch dtype of the weights (``bfloat16`` halves the memory at the same speed)
    dtype: str = "bfloat16"
    #: agent running the model on its GPU (``<Upscaler> AgentUrl``/``AgentToken``);
    #: ``None``: always on this CPU
    agent: AgentClient | None = None

    @classmethod
    def from_config(cls, config: dict[str, Any]) -> Self:
        """Build settings from the ``<Captions>`` section.

        Keys: ``Model``, ``ModelDir`` (default ``<CacheDir>/huggingface``), ``Language``,
        ``ImageSize``, ``MaxTokens``, ``RewriteTokens``, ``ConvertCandidates``,
        ``ConvertWithImage``, ``ConvertExamples``, ``DType`` and ``Backend`` (``agent``,
        the default: on the upscale agent of ``<Upscaler>`` if there is one and it has
        the model, else on the CPU; ``local``: always on the CPU).
        """
        defaults = cls()
        section: dict[str, Any] = config.get("Captions", {})
        cache_dir = config.get("CacheDir")
        if model_dir := section.get("ModelDir"):
            directory = resolve_path(config, model_dir)
        elif cache_dir:
            directory = resolve_path(config, cache_dir) / "huggingface"
        else:
            directory = resolve_path(config, DEFAULT_MODEL_DIR)
        language = str(section.get("Language", defaults.language)).lower()
        if language not in LANGUAGES:
            raise ValueError(f"<Captions> Language must be one of {', '.join(LANGUAGES)}")
        backend = str(section.get("Backend", "agent")).lower()
        if backend not in BACKENDS:
            raise ValueError(f"<Captions> Backend must be one of {', '.join(BACKENDS)}")
        return cls(
            agent=UpscalerSettings.from_config(config).agent if backend == "agent" else None,
            model=str(section.get("Model", defaults.model)),
            model_dir=directory,
            language=language,
            image_size=max(64, int(section.get("ImageSize", defaults.image_size))),
            max_tokens=max(16, int(section.get("MaxTokens", defaults.max_tokens))),
            rewrite_tokens=max(32, int(section.get("RewriteTokens", defaults.rewrite_tokens))),
            convert_candidates=max(
                1, int(section.get("ConvertCandidates", defaults.convert_candidates))
            ),
            convert_with_image=as_bool(
                section.get("ConvertWithImage"), defaults.convert_with_image
            ),
            convert_examples=max(0, int(section.get("ConvertExamples", defaults.convert_examples))),
            dtype=str(section.get("DType", defaults.dtype)),
        )
