import stat
from pathlib import Path

import pytest

from yamm.apps.upscaler import (
    UpscaleCommand,
    UpscaleError,
    command_from_config,
    run_upscale,
    run_upscale_async,
)


def _opt(args: list[str], flag: str) -> str:
    return args[args.index(flag) + 1]


def test_default_args() -> None:
    args = UpscaleCommand(Path("in.png"), Path("out.png")).to_args()
    assert args[0] == "upscayl-bin"
    assert _opt(args, "-n") == "upscayl-standard-4x"
    assert _opt(args, "-s") == "4"
    assert _opt(args, "-g") == "0"
    assert "-t" not in args and "-x" not in args and "-m" not in args


def test_optional_args() -> None:
    cmd = UpscaleCommand(
        Path("in.png"),
        Path("out.webp"),
        models_dir=Path("/models"),
        scale=2,
        gpu_id=1,
        output_format="webp",
        tile_size=200,
        compression=10,
        tta=True,
        extra_args=("-v",),
    )
    args = cmd.to_args()
    assert _opt(args, "-m") == "/models"
    assert _opt(args, "-s") == "2"
    assert _opt(args, "-g") == "1"
    assert _opt(args, "-t") == "200"
    assert _opt(args, "-c") == "10"
    assert args[-2:] == ["-x", "-v"]


@pytest.mark.parametrize(
    "kwargs",
    [{"scale": 0}, {"scale": 8}, {"gpu_id": -2}, {"output_format": "bmp"}, {"compression": 101}],
)
def test_invalid_params(kwargs: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        UpscaleCommand(Path("a"), Path("b"), **kwargs)  # type: ignore[arg-type]


def test_with_paths_keeps_settings() -> None:
    base = UpscaleCommand(Path("a"), Path("b"), scale=2, gpu_id=0)
    other = base.with_paths(Path("c"), Path("d"))
    assert (other.input_path, other.output_path, other.scale) == (Path("c"), Path("d"), 2)


def test_command_from_config() -> None:
    section = {"Binary": "/opt/upscayl-bin", "Model": "m", "GpuId": "0", "Tta": "yes"}
    cmd = command_from_config(section, Path("a"), Path("b"), scale=3)
    assert cmd.binary == Path("/opt/upscayl-bin")
    assert (cmd.model, cmd.gpu_id, cmd.scale, cmd.tta) == ("m", 0, 3, True)


@pytest.fixture
def fake_binary(tmp_path: Path) -> Path:
    """Shell script mimicking upscayl-bin: copies ``-i`` to ``-o``."""
    script = tmp_path / "upscayl-bin"
    script.write_text(
        '#!/bin/sh\nwhile [ $# -gt 0 ]; do case "$1" in\n'
        '  -i) in="$2"; shift 2;; -o) out="$2"; shift 2;; *) shift;;\n'
        'esac; done\ncp "$in" "$out"\n'
    )
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return script


def test_run_upscale(tmp_path: Path, fake_binary: Path) -> None:
    src = tmp_path / "in.png"
    src.write_bytes(b"x")
    cmd = UpscaleCommand(src, tmp_path / "out" / "o.png", binary=fake_binary)
    assert run_upscale(cmd).ok


async def test_run_upscale_async(tmp_path: Path, fake_binary: Path) -> None:
    src = tmp_path / "in.png"
    src.write_bytes(b"x")
    cmd = UpscaleCommand(src, tmp_path / "o.png", binary=fake_binary)
    assert (await run_upscale_async(cmd)).ok


def test_missing_binary(tmp_path: Path) -> None:
    src = tmp_path / "in.png"
    src.write_bytes(b"x")
    cmd = UpscaleCommand(src, tmp_path / "o.png", binary=Path("does-not-exist-bin"))
    with pytest.raises(UpscaleError):
        run_upscale(cmd)


def test_path_formatter_applies_to_file_args() -> None:
    cmd = UpscaleCommand(Path("in.png"), Path("out.png"), models_dir=Path("m"))
    args = cmd.to_args(lambda p: f"W:{p}")
    assert (_opt(args, "-i"), _opt(args, "-o"), _opt(args, "-m")) == (
        "W:in.png",
        "W:out.png",
        "W:m",
    )


def test_missing_model(tmp_path: Path, fake_binary: Path) -> None:
    src = tmp_path / "in.png"
    src.write_bytes(b"x")
    cmd = UpscaleCommand(src, tmp_path / "o.png", binary=fake_binary, models_dir=tmp_path)
    with pytest.raises(UpscaleError, match="upscayl-standard-4x"):
        run_upscale(cmd)
