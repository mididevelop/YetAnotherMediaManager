"""CLIP token counts of SDXL prompts (``specs/prompt-konvertierung.md``, section 4).

SDXL's first text encoder reads prompts with the tokenizer of CLIP ViT-L/14 in chunks of
75 tokens. Only the tokenizer is loaded (a few MB, into the model folder of the
captioner); without it (no ``clip`` extra, offline) the counts are estimated.
"""

import logging
from functools import cache
from pathlib import Path

from yamm.apps.prompt_manager.convert import TokenCounter, estimate_tokens

#: Hugging Face id whose tokenizer SDXL's first text encoder uses
CLIP_TOKENIZER = "openai/clip-vit-large-patch14"

logger = logging.getLogger(__name__)


@cache
def clip_token_counter(model_dir: Path) -> TokenCounter:
    """Return a counter by CLIP's tokenizer, or :func:`estimate_tokens` if it cannot load."""
    try:
        from transformers import AutoTokenizer

        tokenizer = AutoTokenizer.from_pretrained(CLIP_TOKENIZER, cache_dir=model_dir)
    except (ImportError, OSError, ValueError) as exc:
        logger.warning("CLIP tokenizer not available (%s): token counts are estimated", exc)
        return estimate_tokens

    def count(text: str) -> int:
        return len(tokenizer(text, add_special_tokens=False)["input_ids"])

    return count
