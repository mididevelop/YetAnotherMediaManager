"""Image and text encoder of the semantic search (SigLIP 2 via ``transformers``).

torch and transformers are imported only when an encoder is created, so the module
can be imported without the ``clip`` extra.
"""

import importlib.util
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from yamm.apps.semantic_search.models import CLIP_EMBEDDING_DIM

if TYPE_CHECKING:
    from PIL.Image import Image

#: Hugging Face model id: multilingual, 224 px input, 768 features
DEFAULT_MODEL = "google/siglip2-base-patch16-224"
#: SigLIP was trained on texts padded to 64 tokens (shorter padding spoils the result)
TEXT_TOKENS = 64


class ImageTextEncoder(Protocol):
    """Maps images and texts into one vector space (unit vectors)."""

    #: stored with every embedding: vectors of different models are never compared
    model_name: str

    def encode_images(self, images: Sequence[Image]) -> list[list[float]]:
        """Return one vector per RGB image (blocking)."""
        ...

    def encode_text(self, text: str) -> list[float]:
        """Return the vector of a search text (blocking)."""
        ...

    def encode_texts(self, texts: Sequence[str]) -> list[list[float]]:
        """Return one vector per text, e.g. tag names (blocking)."""
        ...


def clip_installed() -> bool:
    """Whether the ``clip`` extra (torch, transformers) is installed."""
    return all(importlib.util.find_spec(name) is not None for name in ("torch", "transformers"))


class SiglipEncoder:
    """SigLIP (2) model and processor from Hugging Face, run on the CPU."""

    def __init__(self, model: str = DEFAULT_MODEL, cache_dir: Path | None = None) -> None:
        """Load the weights (downloaded into ``cache_dir`` on first use; blocking)."""
        import torch
        from transformers import AutoModel, AutoProcessor
        from transformers.utils import logging as hf_logging

        # config warnings about unused token ids and a progress bar per load
        hf_logging.set_verbosity_error()
        hf_logging.disable_progress_bar()
        self.model_name = model
        self._torch = torch
        self._model = AutoModel.from_pretrained(model, cache_dir=cache_dir).eval()
        self._processor = AutoProcessor.from_pretrained(model, cache_dir=cache_dir)

    def encode_images(self, images: Sequence[Image]) -> list[list[float]]:
        """Return one unit vector per RGB image."""
        with self._torch.inference_mode():
            inputs = self._processor(images=list(images), return_tensors="pt")
            return self._unit_vectors(self._model.get_image_features(**inputs))

    def encode_text(self, text: str) -> list[float]:
        """Return the unit vector of ``text`` (lower-cased, as SigLIP was trained)."""
        return self.encode_texts([text])[0]

    def encode_texts(self, texts: Sequence[str]) -> list[list[float]]:
        """Return the unit vectors of ``texts`` (lower-cased, as SigLIP was trained)."""
        with self._torch.inference_mode():
            inputs = self._processor(
                text=[text.lower() for text in texts],
                padding="max_length",
                max_length=TEXT_TOKENS,
                truncation=True,
                return_tensors="pt",
            )
            return self._unit_vectors(self._model.get_text_features(**inputs))

    def _unit_vectors(self, output: Any) -> list[list[float]]:
        # transformers 5 returns a model output whose pooled vector is the embedding
        features = getattr(output, "pooler_output", output)
        if features.shape[-1] != CLIP_EMBEDDING_DIM:
            raise ValueError(
                f"{self.model_name} yields {features.shape[-1]} features, "
                f"expected {CLIP_EMBEDDING_DIM}"
            )
        return self._torch.nn.functional.normalize(features, dim=-1).tolist()
