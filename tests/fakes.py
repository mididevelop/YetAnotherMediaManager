"""Test doubles shared by API and browser tests."""

import stat
import sys
from pathlib import Path

from yamm.apps.duplicate_viewer.models import EMBEDDING_DIM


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
