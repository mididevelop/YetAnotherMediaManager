"""PDF documents: page size and a rendering of the first page (pypdfium2)."""

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from PIL import Image

#: PDF user space units (points) per inch
_POINTS_PER_INCH = 72
#: resolution of the first page for thumbnails and the analysis (an A4 page: 1240 px)
RENDER_DPI = 150


class PdfError(OSError):
    """A PDF file that cannot be read."""


@dataclass(frozen=True, slots=True)
class PdfMeta:
    """Size of the first page (pixels at ``RENDER_DPI``), page count and creation date."""

    width: int
    height: int
    pages: int
    created_at: datetime | None


def _created(raw: str | None) -> datetime | None:
    """Parse a PDF date (``D:YYYYMMDDHHmmSS…``) as naive local time; ``None`` if invalid."""
    if not raw:
        return None
    digits = raw.removeprefix("D:")[:14]
    try:
        parsed = datetime.strptime(digits.ljust(14, "0")[:14], "%Y%m%d%H%M%S")
    except ValueError:
        return None
    return parsed if parsed.year >= 1990 else None


def _scale(dpi: int) -> float:
    return dpi / _POINTS_PER_INCH


def probe(path: Path) -> PdfMeta:
    """Read the first page's size, the page count and the creation date (blocking)."""
    import pypdfium2 as pdfium  # noqa: PLC0415 - loads the PDFium binary only when needed

    try:
        doc = pdfium.PdfDocument(path)
    except pdfium.PdfiumError as exc:
        raise PdfError(f"cannot read {path.name}: {exc}") from exc
    try:
        if len(doc) == 0:
            raise PdfError(f"{path.name} has no pages")
        width, height = doc[0].get_size()
        scale = _scale(RENDER_DPI)
        created = _created(doc.get_metadata_dict().get("CreationDate"))
        return PdfMeta(round(width * scale), round(height * scale), len(doc), created)
    finally:
        doc.close()


def first_page(path: Path, dpi: int = RENDER_DPI) -> Image.Image:
    """Render the first page of ``path`` as an RGB image on white (blocking)."""
    import pypdfium2 as pdfium  # noqa: PLC0415

    try:
        doc = pdfium.PdfDocument(path)
    except pdfium.PdfiumError as exc:
        raise PdfError(f"cannot read {path.name}: {exc}") from exc
    try:
        if len(doc) == 0:
            raise PdfError(f"{path.name} has no pages")
        # pypdfium2 infers ``int`` from its default; any positive float is meant
        bitmap = doc[0].render(scale=_scale(dpi))  # pyright: ignore[reportArgumentType]
        return bitmap.to_pil().convert("RGB")
    except pdfium.PdfiumError as exc:
        raise PdfError(f"cannot render {path.name}: {exc}") from exc
    finally:
        doc.close()
