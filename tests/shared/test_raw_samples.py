"""Real camera RAW files: EXIF, preview, development, time and memory (opt-in).

The files lie outside the repository: in ``var/raw-samples/`` (ignored by git) or in the
folder ``YAMM_RAW_SAMPLES`` names. Without files the tests are deselected (as in CI,
where a skipped test fails), without the ``raw`` extra skipped. Each file gets one line
of measurements in the output::

    uv run pytest tests/shared/test_raw_samples.py -s

A JPEG of the same name next to a RAW file is checked as its pair, an XMP sidecar
(``DSC0001.ARW.xmp``) as its metadata.
"""

import io
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
from PIL import Image

from yamm.apps.darktable_manager.tags import INTERNAL_PREFIX
from yamm.apps.thumbnail_viewer.xmp import (
    XmpMetadata,
    parse_sidecar,
    read_sidecar,
    render_sidecar,
)
from yamm.shared.exif import read_exif
from yamm.shared.files import is_raw
from yamm.shared.raw import (
    MIN_DISPLAY_PREVIEW,
    pair_companions,
    raw_installed,
    raw_picture,
    read_raw,
)

ROOT = Path(__file__).resolve().parents[2]
SAMPLES = Path(os.environ.get("YAMM_RAW_SAMPLES", ROOT / "var" / "raw-samples"))
FILES = sorted(p for p in SAMPLES.iterdir() if is_raw(p)) if SAMPLES.is_dir() else []

#: EXIF values every camera RAW file should give (the lens is only reported)
REQUIRED = ("camera_maker", "camera_model", "exposure_time", "aperture", "iso", "focal_length")

#: run in a fresh interpreter: the peak memory of the work, apart from the imports
#: (``VmHWM`` starts anew with the program; ``ru_maxrss`` would keep pytest's peak)
MEASURE = """
import json, re, sys, time
from pathlib import Path
from yamm.shared.raw import MIN_DISPLAY_PREVIEW, raw_picture
from yamm.shared.thumbnails import ensure_thumbnail

def peak():
    status = Path("/proc/self/status").read_text()
    return int(re.search(r"VmHWM:\\s+(\\d+)", status).group(1))

path, cache = Path(sys.argv[1]), Path(sys.argv[2])
base = peak()
start = time.perf_counter()
ensure_thumbnail(path, cache / "thumb.webp", (256, 256))
thumb = time.perf_counter() - start
after_thumb = peak()
start = time.perf_counter()
with raw_picture(path, MIN_DISPLAY_PREVIEW) as picture:
    picture.load()
display = time.perf_counter() - start
top = peak()
print(json.dumps({
    "thumb_s": thumb, "display_s": display,
    "thumb_mb": (after_thumb - base) / 1024, "peak_mb": (top - base) / 1024,
}))
"""

pytestmark = [
    pytest.mark.raw_samples,
    pytest.mark.skipif(not raw_installed(), reason="needs uv sync --extra raw"),
]
LINUX = Path("/proc/self/status").is_file()


def _report(capsys: pytest.CaptureFixture[str], path: Path, text: str) -> None:
    with capsys.disabled():
        print(f"\n  {path.name}: {text}")


def _landscape(width: int, height: int) -> bool:
    return width >= height


def _same_shape(size: tuple[int, int], width: int, height: int) -> bool:
    """Whether ``size`` has the aspect ratio of ``width``×``height`` (no crop, not turned)."""
    return abs((size[0] / size[1]) / (width / height) - 1) <= 0.03  # noqa: PLR2004


def _embedded(path: Path) -> tuple[int, int] | None:
    """Size of the preview the camera embedded, as stored (``None``: none)."""
    import rawpy  # noqa: PLC0415

    with rawpy.imread(str(path)) as raw:
        try:
            thumb = raw.extract_thumb()
        except rawpy.LibRawError:
            return None
        if thumb.format != rawpy.ThumbFormat.JPEG:
            height, width = thumb.data.shape[:2]
            return width, height
        with Image.open(io.BytesIO(thumb.data)) as img:
            return img.size


def _source(size: tuple[int, int], embedded: tuple[int, int] | None) -> str:
    """Where a picture of ``size`` came from: the embedded preview or the development."""
    if embedded is None:
        return "entwickelt"
    for scale in (1, 2, 4, 8):  # JPEG previews may be decoded at a reduced scale
        scaled = sorted(-(-side // scale) for side in embedded)
        if sorted(size) == scaled:
            return "aus der Vorschau" + (f" (1/{scale})" if scale > 1 else "")
    return "entwickelt"


@pytest.mark.parametrize("path", FILES, ids=[p.name for p in FILES])
def test_exif_of_a_sample(path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    info = read_raw(path)
    assert info.width and info.height, "no size"
    assert info.taken_at is not None, "no capture date"
    missing = [key for key in REQUIRED if info.camera.get(key) is None]
    assert not missing, f"missing EXIF values: {missing}"
    # the catalog reads EXIF through read_exif: it must agree with read_raw
    exif = read_exif(path)
    assert (exif.camera_model, exif.taken_at) == (info.camera["camera_model"], info.taken_at)
    camera = info.camera
    exposure = float(camera["exposure_time"])  # type: ignore[arg-type]
    shutter = f"1/{1 / exposure:.0f} s" if exposure < 1 else f"{exposure:g} s"
    _report(
        capsys,
        path,
        f"{info.width}×{info.height} · {info.taken_at:%Y-%m-%d %H:%M:%S} · "
        f"{camera['camera_maker']} {camera['camera_model']} · "
        f"{camera.get('lens') or 'Objektiv unbekannt'} · {shutter} "
        f"f/{camera['aperture']} ISO {camera['iso']} {camera['focal_length']} mm",
    )


@pytest.mark.parametrize("path", FILES, ids=[p.name for p in FILES])
def test_preview_of_a_sample(path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    info = read_raw(path)
    embedded = _embedded(path)
    with raw_picture(path) as preview:
        preview_size = preview.size
        assert _same_shape(preview.size, info.width, info.height), (
            f"preview {preview.size} is turned or cropped ({info.width}×{info.height})"
        )
        assert preview.getextrema() != ((0, 0), (0, 0), (0, 0)), "preview is black"
    with raw_picture(path, MIN_DISPLAY_PREVIEW) as display:
        display_size = display.size
        assert _same_shape(display.size, info.width, info.height)
    stored = f"{embedded[0]}×{embedded[1]}" if embedded else "keine"
    _report(
        capsys,
        path,
        f"eingebettet {stored} · Vorschaubild {_source(preview_size, embedded)} "
        f"({preview_size[0]}×{preview_size[1]}) · Darstellungskopie "
        f"{_source(display_size, embedded)} ({display_size[0]}×{display_size[1]})",
    )


@pytest.mark.parametrize("path", FILES, ids=[p.name for p in FILES])
@pytest.mark.skipif(not LINUX, reason="measures the memory through /proc")
def test_thumbnail_time_and_memory_of_a_sample(
    path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    done = subprocess.run(
        [sys.executable, "-c", MEASURE, str(path), str(tmp_path)],
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )
    assert done.returncode == 0, done.stderr
    m = json.loads(done.stdout.strip().splitlines()[-1])
    info = read_raw(path)
    with Image.open(tmp_path / "thumb.webp") as thumb:
        assert max(thumb.size) == 256  # noqa: PLR2004
        assert _same_shape(thumb.size, info.width, info.height), "thumbnail is cropped"
    size_mb = path.stat().st_size / 2**20
    _report(
        capsys,
        path,
        f"{size_mb:.0f} MB · Vorschaubild {m['thumb_s']:.2f} s (+{m['thumb_mb']:.0f} MB) · "
        f"Darstellungskopie {m['display_s']:.2f} s · Speicherspitze +{m['peak_mb']:.0f} MB",
    )


@pytest.mark.parametrize("path", FILES, ids=[p.name for p in FILES])
def test_pair_and_sidecar_of_a_sample(path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    jpegs = [p for p in path.parent.iterdir() if p.stem.lower() == path.stem.lower()]
    pairing = pair_companions([path, *jpegs])
    jpeg = pairing.pairs.get(path)
    notes = []
    if jpeg is not None:
        info = read_raw(path)
        with Image.open(jpeg) as img:
            width, height = img.size
        if read_exif(jpeg).orientation in {5, 6, 7, 8}:
            width, height = height, width
        assert _landscape(width, height) == _landscape(info.width, info.height)
        notes.append(f"Paar mit {jpeg.name}")
    sidecar = read_sidecar(path)
    if sidecar is not None:
        # what the folder import takes: Darktable's own darktable|… tags are dropped
        tags = [t for t in sidecar.tags if not t.startswith(INTERNAL_PREFIX)]
        internal = len(sidecar.tags) - len(tags)
        texts = [f for f in ("title", "description", "creator", "rights") if getattr(sidecar, f)]
        xmp = next((s for s in _sidecar_files(path) if s.is_file()), None)
        history = len(re.findall(r"darktable:operation=", xmp.read_text())) if xmp else 0
        notes.append(
            f"Sidecar: {sidecar.rating} Sterne"
            + (", abgelehnt" if sidecar.rejected else "")
            + f", Farben {list(sidecar.color_labels) or '–'}, Tags {tags or '–'}"
            + (f" (+{internal} von Darktable, nicht übernommen)" if internal else "")
            + f", Texte {texts or '–'}"
            + (f", Darktable-Bearbeitung: {history} Schritte" if history else "")
        )
    _report(capsys, path, " · ".join(notes) or "kein JPEG, kein Sidecar daneben")


def _sidecar_files(path: Path) -> list[Path]:
    """The sidecar names YAMM reads, in order (``a.NEF.xmp``, ``a.xmp``)."""
    return [path.with_name(path.name + ".xmp"), path.with_suffix(".xmp")]


DARKTABLE_NS = "http://darktable.sf.net/"
#: Darktable properties YAMM writes itself (the colour labels in Darktable's form)
MANAGED = {f"{{{DARKTABLE_NS}}}colorlabels"}
SIDECARS = [s for p in FILES for s in _sidecar_files(p)[:1] if s.is_file()]


def _darktable_parts(content: bytes) -> tuple[dict[str, str], list[str]]:
    """Darktable's attributes and elements of an XMP sidecar, canonical (order kept)."""
    import xml.etree.ElementTree as ET  # noqa: N817, PLC0415

    root = ET.fromstring(content)  # noqa: S314 - the user's own file
    attributes: dict[str, str] = {}
    elements: list[str] = []
    for node in root.iter():
        if node.tag.endswith("Description"):
            attributes.update(
                (key, value)
                for key, value in node.attrib.items()
                if key.startswith(f"{{{DARKTABLE_NS}}}")
            )
        if node.tag.startswith(f"{{{DARKTABLE_NS}}}") and node.tag not in MANAGED:
            elements.append(ET.canonicalize(ET.tostring(node), strip_text=True))
    return attributes, [e for e in elements if e]


@pytest.mark.parametrize("sidecar", SIDECARS, ids=[s.name for s in SIDECARS])
def test_xmp_export_keeps_darktables_data(
    sidecar: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Merge YAMM's fields into a copy of the sidecar (in memory; the file stays)."""
    original = sidecar.read_bytes()
    meta = XmpMetadata(rating=3, color_labels=(1,), tags=("YAMM|Test",), title="Prüfung")
    merged = render_sidecar(meta, original)
    assert parse_sidecar(merged) == meta
    before, after = _darktable_parts(original), _darktable_parts(merged)
    assert after[0] == before[0], "Darktable's attributes changed"
    assert after[1] == before[1], "Darktable's history or masks changed"
    assert sidecar.read_bytes() == original
    _report(
        capsys,
        sidecar,
        f"XMP-Export behält {len(before[0])} Darktable-Attribute und "
        f"{len(before[1])} Darktable-Elemente (Historie, Masken) unverändert",
    )
