"""Test doubles shared by API and browser tests."""

import stat
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from yamm.apps.duplicate_finder.models import EMBEDDING_DIM
from yamm.apps.semantic_search.encoder import DEFAULT_MODEL
from yamm.apps.semantic_search.models import CLIP_EMBEDDING_DIM

if TYPE_CHECKING:
    from PIL.Image import Image

    from yamm.apps.captioner.model import Caption
    from yamm.apps.semantic_search.settings import SearchSettings


class FakeCNN:
    """Files sharing the first letter of their name get identical embeddings."""

    def encode_images(self, image_dir: Path, recursive: bool = False) -> dict[str, object]:
        files = sorted(p for p in Path(image_dir).rglob("*.png"))
        return {str(p.relative_to(image_dir)): self._vec(p.name[0]) for p in files}

    def encode_image(self, image_file: Path) -> object:
        return self._vec(Path(image_file).name[0])

    @staticmethod
    def _vec(letter: str) -> object:
        import numpy as np

        vec = np.zeros(EMBEDDING_DIM, dtype=np.float32)
        vec[ord(letter) % EMBEDDING_DIM] = 1.0
        return vec

    def find_duplicates(self, encoding_map: dict[str, object], **_: object) -> dict:
        return {
            name: [
                (other, 1.0)
                for other, v in encoding_map.items()
                if other != name and (v == vec).all()
            ]
            for name, vec in encoding_map.items()
        }


class FakeEncoder:
    """Semantic search without a model: an image is its dominant colour channel.

    Images get the unit vector of channel 0 (red), 1 (green) or 2 (blue); the texts
    ``red``, ``green`` and ``blue`` hit them exactly, any other text gets channel 3.
    """

    COLOURS = ("red", "green", "blue")

    def __init__(self, settings: SearchSettings | None = None) -> None:
        """Take the model name of ``settings`` (default: SigLIP 2 base)."""
        self.model_name = settings.model if settings is not None else DEFAULT_MODEL
        #: number of images and of texts (in batches) encoded
        self.encoded = self.texts_encoded = 0

    def encode_images(self, images: Sequence[Image]) -> list[list[float]]:
        self.encoded += len(images)
        vectors = []
        for image in images:
            pixel = image.resize((1, 1)).getpixel((0, 0))
            vectors.append(self._vec(max(range(3), key=lambda c: pixel[c])))
        return vectors

    def encode_text(self, text: str) -> list[float]:
        return self._vec(self.COLOURS.index(text.lower()) if text.lower() in self.COLOURS else 3)

    def encode_texts(self, texts: Sequence[str]) -> list[list[float]]:
        self.texts_encoded += len(texts)
        return [self.encode_text(text) for text in texts]

    @staticmethod
    def _vec(index: int) -> list[float]:
        vec = [0.0] * CLIP_EMBEDDING_DIM
        vec[index] = 1.0
        return vec


class FakeCaptioner:
    """Captioner without a model: names the dominant colour channel, remembers the hints."""

    COLOURS = ("Rot", "Grün", "Blau")
    model_name = "fake/vlm"

    def __init__(self, settings: object = None) -> None:
        #: prompt hints handed over, one per described image
        self.hints: list[str | None] = []
        #: sizes of the sheets shown when asked for topic names
        self.sheets: list[tuple[int, int]] = []

    def describe(self, image: Image, hint: str | None = None) -> Caption:
        from yamm.apps.captioner.model import Caption

        self.hints.append(hint)
        pixel = image.resize((1, 1)).getpixel((0, 0))
        colour = self.COLOURS[max(range(3), key=lambda c: pixel[c])]
        return Caption(colour, f"Ein {colour.lower()}es Bild.")

    def rewrite(self, instruction: str, text: str) -> str:
        """Return the text in capitals, so a conversion is recognisable."""
        return text.upper()

    def ask(self, image: Image, question: str) -> str:
        """Choose the tag named like the dominant colour from the offered list, if any.

        Asked for titles (topic names) it names all colours, whatever is shown.
        """
        if "Tags:" not in question:
            self.sheets.append(image.size)
            return (
                "1. Green\n2. „Blue“\n- red\nEin ganzer Satz, der viel zu lang für einen Titel ist."
            )
        pixel = image.resize((1, 1)).getpixel((0, 0))
        colour = self.COLOURS[max(range(3), key=lambda c: pixel[c])]
        offered = [t.strip() for t in question.rsplit("Tags:", 1)[-1].split(";")]
        return "; ".join(t for t in offered if t.lower().endswith(colour.lower())) or "keine"


def write_fake_upscayl(directory: Path) -> Path:
    """Write an executable mimicking ``upscayl-bin`` (Pillow resize by ``-s``).

    Inputs whose name contains ``broken`` fail with exit code 1 and a message on stderr.
    """
    script = directory / "upscayl-bin"
    script.write_text(
        f"#!{sys.executable}\n"
        "import sys\n"
        "from PIL import Image\n"
        "a = dict(zip(sys.argv[1::2], sys.argv[2::2]))\n"
        "if 'broken' in a['-i']:\n"
        "    sys.exit('decode image failed')\n"
        "img = Image.open(a['-i'])\n"
        "s = int(a['-s'])\n"
        "img.resize((img.width * s, img.height * s)).save(a['-o'])\n"
    )
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return script
