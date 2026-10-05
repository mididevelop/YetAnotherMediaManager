"""Command objects describing an ``upscayl-bin`` (realesrgan-ncnn-vulkan) invocation.

The command is a pure value object: building the argument vector has no side effects,
so it can be tested without the binary and executed by :mod:`yamm.apps.upscaler.runner`.
"""

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Self

DEFAULT_BINARY = Path("upscayl-bin")
DEFAULT_MODEL = "upscayl-standard-4x"
OUTPUT_FORMATS = frozenset({"png", "jpg", "webp"})
SCALES = frozenset({2, 3, 4})


@dataclass(frozen=True, slots=True)
class UpscaleCommand:
    """A single upscaling job for the Vulkan-based ``upscayl-bin`` executable.

    ``gpu_id`` defaults to ``0`` (AMD RX 5500). ``tile_size`` of ``0`` lets the binary
    choose automatically; ``None`` values are simply omitted from the argument vector.
    """

    input_path: Path
    output_path: Path
    binary: Path = DEFAULT_BINARY
    model: str = DEFAULT_MODEL
    models_dir: Path | None = None
    scale: int = 4
    gpu_id: int = 0
    output_format: str = "png"
    tile_size: int | None = None
    compression: int | None = None
    tta: bool = False
    extra_args: tuple[str, ...] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        """Validate parameters before the binary ever sees them."""
        if self.scale not in SCALES:
            raise ValueError(f"scale must be one of {sorted(SCALES)}, got {self.scale}")
        if self.gpu_id < -1:
            raise ValueError(f"gpu_id must be >= -1 (-1 = CPU), got {self.gpu_id}")
        if self.output_format not in OUTPUT_FORMATS:
            raise ValueError(f"unsupported output format {self.output_format!r}")
        if self.tile_size is not None and self.tile_size < 0:
            raise ValueError(f"tile_size must be >= 0, got {self.tile_size}")
        if self.compression is not None and not 0 <= self.compression <= 100:
            raise ValueError(f"compression must be in 0..100, got {self.compression}")

    def with_paths(self, input_path: Path, output_path: Path) -> Self:
        """Return a copy targeting other files, keeping all model/GPU settings."""
        return replace(self, input_path=input_path, output_path=output_path)

    def to_args(self, path_str: Callable[[Path], str] = str) -> list[str]:
        """Build the argument vector for :func:`subprocess.run`.

        ``path_str`` renders file paths for the binary, e.g. as Windows paths when a
        Windows ``.exe`` is called from WSL.
        """
        args = [
            str(self.binary),
            "-i", path_str(self.input_path),
            "-o", path_str(self.output_path),
            "-n", self.model,
            "-s", str(self.scale),
            "-g", str(self.gpu_id),
            "-f", self.output_format,
        ]  # fmt: skip
        if self.models_dir is not None:
            args += ["-m", path_str(self.models_dir)]
        if self.tile_size is not None:
            args += ["-t", str(self.tile_size)]
        if self.compression is not None:
            args += ["-c", str(self.compression)]
        if self.tta:
            args.append("-x")
        args.extend(self.extra_args)
        return args


def command_from_config(
    section: dict[str, Any], input_path: Path, output_path: Path, **overrides: Any
) -> UpscaleCommand:
    """Build an :class:`UpscaleCommand` from an ``<Upscaler>`` config section.

    Recognised keys: ``Binary``, ``ModelsDir``, ``Model``, ``Scale``, ``GpuId``,
    ``Format``, ``TileSize``, ``Compression``, ``Tta``. ``overrides`` take precedence
    and use the dataclass field names (e.g. ``scale=2``).
    """
    params: dict[str, Any] = {}
    if (binary := section.get("Binary")) is not None:
        params["binary"] = Path(binary)
    if (models_dir := section.get("ModelsDir")) is not None:
        params["models_dir"] = Path(models_dir)
    if (model := section.get("Model")) is not None:
        params["model"] = str(model)
    if (fmt := section.get("Format")) is not None:
        params["output_format"] = str(fmt).lower()
    for key, name in (
        ("Scale", "scale"),
        ("GpuId", "gpu_id"),
        ("TileSize", "tile_size"),
        ("Compression", "compression"),
    ):
        if (value := section.get(key)) is not None:
            params[name] = int(value)
    if (tta := section.get("Tta")) is not None:
        params["tta"] = str(tta).lower() in {"1", "true", "yes", "on"}
    params.update(overrides)
    return UpscaleCommand(input_path=input_path, output_path=output_path, **params)
