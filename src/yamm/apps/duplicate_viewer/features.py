"""CNN feature extraction via ``imagededup`` (requires the ``ml`` extra).

``imagededup`` ships no ResNet-50, so a torchvision ResNet-50 truncated after ``layer3``
(1024 channels) plus global average pooling is plugged in as a ``CustomModel``. This
yields exactly :data:`~yamm.apps.duplicate_viewer.models.EMBEDDING_DIM` features.
"""

from pathlib import Path

import numpy as np
import torch
from imagededup.methods import CNN
from imagededup.utils import CustomModel
from torchvision.models import ResNet50_Weights, resnet50

from yamm.apps.duplicate_viewer.models import EMBEDDING_DIM

MODEL_NAME = "resnet50_layer3_gap"


class ResNet50Layer3(torch.nn.Module):
    """ResNet-50 up to ``layer3`` with global average pooling (1024-d output)."""

    transform = ResNet50_Weights.IMAGENET1K_V2.transforms()

    def __init__(self) -> None:
        """Load ImageNet weights and drop ``layer4`` and the classifier head."""
        super().__init__()
        net = resnet50(weights=ResNet50_Weights.IMAGENET1K_V2).eval()
        self.body = torch.nn.Sequential(
            net.conv1, net.bn1, net.relu, net.maxpool, net.layer1, net.layer2, net.layer3
        )
        self.pool = torch.nn.AdaptiveAvgPool2d(1)

    @torch.inference_mode()
    def forward(self, x: torch.Tensor) -> torch.Tensor:
        """Return a ``(batch, 1024)`` feature tensor."""
        return self.pool(self.body(x)).flatten(1)


def create_cnn(*, verbose: bool = False) -> CNN:
    """Create an ``imagededup`` CNN using the 1024-d ResNet-50 extractor."""
    model = ResNet50Layer3()
    config = CustomModel(name=MODEL_NAME, model=model, transform=model.transform)
    return CNN(verbose=verbose, model_config=config)


def _to_list(vector: np.ndarray) -> list[float]:
    """Flatten an encoding and check its dimension."""
    flat = np.asarray(vector, dtype=np.float32).reshape(-1)
    if flat.size != EMBEDDING_DIM:
        raise ValueError(f"expected {EMBEDDING_DIM} features, got {flat.size}")
    return flat.tolist()


def encode_file(cnn: CNN, image: Path) -> list[float]:
    """Compute the embedding of a single image."""
    return _to_list(cnn.encode_image(image_file=image))


def encode_folder(cnn: CNN, folder: Path, *, recursive: bool = True) -> dict[Path, list[float]]:
    """Compute embeddings for all images in ``folder``, keyed by absolute path."""
    encodings = cnn.encode_images(image_dir=folder, recursive=recursive)
    root = folder.absolute()
    return {root / name: _to_list(vec) for name, vec in encodings.items()}
