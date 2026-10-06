"""CNN feature extraction via ``imagededup`` (requires the ``ml`` extra).

``imagededup`` ships no ResNet-50, so a torchvision ResNet-50 truncated after ``layer3``
(1024 channels) is plugged in as a ``CustomModel``. This yields exactly
:data:`~yamm.apps.duplicate_finder.models.EMBEDDING_DIM` features.

Generalized-mean (GeM, p=3) pooling is used instead of average pooling: on real photos
with edited copies (resize+JPEG, crop, brightness, flip) it found all duplicates at cosine
distance 0.05 with half the false pairs of average pooling. ``layer4`` (2048-d) was worse.
"""

import warnings
from pathlib import Path

import numpy as np
import torch
from imagededup.methods import CNN
from imagededup.utils import CustomModel
from torchvision.models import ResNet50_Weights, resnet50

from yamm.apps.duplicate_finder.models import EMBEDDING_DIM

MODEL_NAME = "resnet50_layer3_gem"

# imagededup warns unconditionally whenever ``find_duplicates`` gets an ``encoding_map``
# (cnn.py, "num_enc_workers has no effect"), even if the parameter was never set. We pass
# precomputed encodings on purpose, so silence exactly this message.
warnings.filterwarnings(
    "ignore",
    message="Parameter num_enc_workers has no effect",
    category=RuntimeWarning,
    module="imagededup",
)


class GeM(torch.nn.Module):
    """Generalized-mean pooling over the spatial dimensions."""

    def __init__(self, p: float = 3.0, eps: float = 1e-6) -> None:
        """Set the pooling exponent ``p`` (1 = average, large = max pooling)."""
        super().__init__()
        self.p = p
        self.eps = eps

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        """Pool ``(batch, channels, h, w)`` to ``(batch, channels)``."""
        return x.clamp(min=self.eps).pow(self.p).mean(dim=(2, 3)).pow(1.0 / self.p)


class ResNet50Layer3(torch.nn.Module):
    """ResNet-50 up to ``layer3`` with GeM pooling (1024-d output)."""

    transform = ResNet50_Weights.IMAGENET1K_V2.transforms()

    def __init__(self) -> None:
        """Load ImageNet weights and drop ``layer4`` and the classifier head."""
        super().__init__()
        net = resnet50(weights=ResNet50_Weights.IMAGENET1K_V2).eval()
        self.body = torch.nn.Sequential(
            net.conv1, net.bn1, net.relu, net.maxpool, net.layer1, net.layer2, net.layer3
        )
        self.pool = GeM()

    @torch.inference_mode()
    def forward(self, x: torch.Tensor) -> torch.Tensor:
        """Return a ``(batch, 1024)`` feature tensor."""
        return self.pool(self.body(x))


def create_cnn(*, verbose: bool = False) -> CNN:
    """Create an ``imagededup`` CNN using the 1024-d ResNet-50 extractor."""
    model = ResNet50Layer3()
    config = CustomModel(name=MODEL_NAME, model=model, transform=model.transform)
    return CNN(verbose=verbose, model_config=config)


def to_vector(vector: np.ndarray) -> list[float]:
    """Flatten an encoding and check its dimension."""
    flat = np.asarray(vector, dtype=np.float32).reshape(-1)
    if flat.size != EMBEDDING_DIM:
        raise ValueError(f"expected {EMBEDDING_DIM} features, got {flat.size}")
    return flat.tolist()


def encode_file(cnn: CNN, image: Path) -> list[float]:
    """Compute the embedding of a single image."""
    return to_vector(cnn.encode_image(image_file=image))


def encode_folder(cnn: CNN, folder: Path, *, recursive: bool = True) -> dict[Path, list[float]]:
    """Compute embeddings for all images in ``folder``, keyed by absolute path."""
    encodings = cnn.encode_images(image_dir=folder, recursive=recursive)
    root = folder.absolute()
    return {root / name: to_vector(vec) for name, vec in encodings.items()}
