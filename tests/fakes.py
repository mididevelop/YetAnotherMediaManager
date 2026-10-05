"""Test doubles shared by API and browser tests."""

from pathlib import Path

import numpy as np

from yamm.apps.duplicate_viewer.models import EMBEDDING_DIM


class FakeCNN:
    """Files sharing the first letter of their name get identical embeddings."""

    def encode_images(self, image_dir: Path, recursive: bool = False) -> dict[str, object]:
        files = sorted(p for p in Path(image_dir).rglob("*.png"))
        return {str(p.relative_to(image_dir)): self._vec(p.name[0]) for p in files}

    @staticmethod
    def _vec(letter: str) -> object:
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
