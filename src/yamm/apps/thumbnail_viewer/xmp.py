"""XMP sidecar files: write the catalog metadata for other DAM tools and read it back.

Written fields (understood by Lightroom, digiKam, darktable, …):

* ``xmp:Rating``             0-5 stars, ``-1`` = rejected
* ``xmp:Label``              first color label as name (``Red`` …)
* ``darktable:colorlabels``  all color labels (0 = red … 4 = purple)
* ``dc:subject``             every tag level as a flat keyword
* ``lr:hierarchicalSubject`` full tag paths (``Places|City``)
* ``digiKam:TagsList``       full tag paths in digiKam's notation (``Places/City``)
* ``dc:description``         the image's description, else its generation prompt (shown
  as description/caption by most tools)
* ``dc:title``, ``dc:creator``, ``dc:publisher``, ``dc:rights``, ``acdsee:notes``  the
  descriptive fields, in the properties Darktable uses
* ``exif:GPSLatitude``, ``exif:GPSLongitude`` (``48,8.22N``), ``exif:GPSAltitude`` and
  ``exif:GPSAltitudeRef``  where the image was taken (``specs/gps.md``)

Text fields and a position without a value leave what the file already has untouched.

An existing sidecar (e.g. darktable's with its edit history) is merged: only these
fields are replaced, everything else is kept. Files are replaced atomically.
"""

import os
import threading
import xml.etree.ElementTree as ET
from collections.abc import Iterable
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path

from yamm.shared.geo import (
    GeoPoint,
    from_xmp_altitude,
    from_xmp_coordinate,
    point_or_none,
    xmp_altitude,
    xmp_coordinate,
)

NS = {
    "x": "adobe:ns:meta/",
    "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
    "xmp": "http://ns.adobe.com/xap/1.0/",
    "dc": "http://purl.org/dc/elements/1.1/",
    "lr": "http://ns.adobe.com/lightroom/1.0/",
    "digiKam": "http://www.digikam.org/ns/1.0/",
    "darktable": "http://darktable.sf.net/",
    "acdsee": "http://ns.acdsee.com/iptc/1.0/",
    "exif": "http://ns.adobe.com/exif/1.0/",
}
#: further prefixes commonly found in sidecars, kept readable when merging
_KNOWN_PREFIXES = NS | {
    "xmpMM": "http://ns.adobe.com/xap/1.0/mm/",
    "tiff": "http://ns.adobe.com/tiff/1.0/",
    "photoshop": "http://ns.adobe.com/photoshop/1.0/",
    "crs": "http://ns.adobe.com/camera-raw-settings/1.0/",
    "aux": "http://ns.adobe.com/exif/1.0/aux/",
}
LABEL_NAMES = ("Red", "Yellow", "Green", "Blue", "Purple")
_XML_LANG = "{http://www.w3.org/XML/1998/namespace}lang"
_REJECTED = -1


def _q(prefix: str, name: str) -> str:
    return f"{{{NS[prefix]}}}{name}"


#: properties owned by YAMM: removed from a merged sidecar before writing them anew
_MANAGED = (
    _q("xmp", "Rating"),
    _q("xmp", "Label"),
    _q("darktable", "colorlabels"),
    _q("dc", "subject"),
    _q("lr", "hierarchicalSubject"),
    _q("digiKam", "TagsList"),
)


@dataclass(frozen=True, slots=True)
class XmpMetadata:
    """The metadata exchanged via sidecars."""

    rating: int = 0
    rejected: bool = False
    color_labels: tuple[int, ...] = ()
    tags: tuple[str, ...] = field(default_factory=tuple)
    #: e.g. the generation prompt; ``None`` keeps a description already in the file
    description: str | None = None
    title: str | None = None
    creator: str | None = None
    publisher: str | None = None
    rights: str | None = None
    notes: str | None = None
    #: where the image was taken; ``None`` keeps a position already in the file
    location: GeoPoint | None = None


def sidecar_path(image: Path) -> Path:
    """Return ``image.jpg.xmp`` (darktable/digiKam naming, unique per file)."""
    return image.with_name(f"{image.name}.xmp")


def _candidates(image: Path) -> list[Path]:
    """Sidecar names in use: ``image.jpg.xmp`` (darktable, digiKam), ``image.xmp`` (Adobe)."""
    return [sidecar_path(image), image.with_suffix(".xmp")]


# --- writing ---------------------------------------------------------------------------


def _bag(parent: ET.Element, prop: str, kind: str, values: Iterable[str]) -> None:
    container = ET.SubElement(ET.SubElement(parent, prop), _q("rdf", kind))
    for value in values:
        ET.SubElement(container, _q("rdf", "li")).text = value


def _keywords(tags: Iterable[str]) -> list[str]:
    """Every level of every tag once, in first-seen order."""
    seen: dict[str, None] = {}
    for tag in tags:
        seen.update(dict.fromkeys(tag.split("|")))
    return list(seen)


def _apply(description: ET.Element, meta: XmpMetadata) -> None:
    """Replace the managed properties of ``description`` with ``meta``."""
    for prop in _MANAGED:
        description.attrib.pop(prop, None)
        for child in description.findall(prop):
            description.remove(child)
    description.set(_q("xmp", "Rating"), str(_REJECTED if meta.rejected else meta.rating))
    labels = sorted(set(meta.color_labels))
    if labels:
        description.set(_q("xmp", "Label"), LABEL_NAMES[labels[0]])
        _bag(description, _q("darktable", "colorlabels"), "Seq", map(str, labels))
    tags = sorted(set(meta.tags))
    if tags:
        _bag(description, _q("dc", "subject"), "Bag", _keywords(tags))
        _bag(description, _q("lr", "hierarchicalSubject"), "Bag", tags)
        _bag(description, _q("digiKam", "TagsList"), "Seq", (t.replace("|", "/") for t in tags))
    for (prefix, name), kind in _TEXT_PROPS.items():
        if value := getattr(meta, name):  # the fields are named like the properties
            _set_text(description, _q(prefix, name), kind, value)
    if meta.location is not None:
        _set_location(description, meta.location)


#: the position's properties (replaced together)
_GPS_PROPS = tuple(
    _q("exif", name) for name in ("GPSLatitude", "GPSLongitude", "GPSAltitude", "GPSAltitudeRef")
)


def _set_location(description: ET.Element, point: GeoPoint) -> None:
    """Replace the position properties of ``description`` with ``point``."""
    for prop in _GPS_PROPS:
        description.attrib.pop(prop, None)
        for child in description.findall(prop):
            description.remove(child)
    description.set(_q("exif", "GPSLatitude"), xmp_coordinate(point.latitude, latitude=True))
    description.set(_q("exif", "GPSLongitude"), xmp_coordinate(point.longitude, latitude=False))
    if point.altitude is not None:
        altitude, ref = xmp_altitude(point.altitude)
        description.set(_q("exif", "GPSAltitude"), altitude)
        description.set(_q("exif", "GPSAltitudeRef"), ref)


def _location(description: ET.Element) -> GeoPoint | None:
    """Return the position written in ``description`` (``None``: none or unreadable)."""
    lat = next(iter(_values(description, _q("exif", "GPSLatitude"))), None)
    lon = next(iter(_values(description, _q("exif", "GPSLongitude"))), None)
    if lat is None or lon is None:
        return None
    alt = next(iter(_values(description, _q("exif", "GPSAltitude"))), None)
    ref = next(iter(_values(description, _q("exif", "GPSAltitudeRef"))), None)
    return point_or_none(
        from_xmp_coordinate(lat),
        from_xmp_coordinate(lon),
        from_xmp_altitude(alt, ref) if alt else None,
    )


#: text properties and their RDF container (``None``: a plain element)
_TEXT_PROPS: dict[tuple[str, str], str | None] = {
    ("dc", "description"): "Alt",
    ("dc", "title"): "Alt",
    ("dc", "creator"): "Seq",
    ("dc", "publisher"): "Bag",
    ("dc", "rights"): "Alt",
    ("acdsee", "notes"): None,
}


def _set_text(description: ET.Element, prop: str, kind: str | None, value: str) -> None:
    """Replace ``prop`` with ``value`` (language alternative, list or plain text)."""
    description.attrib.pop(prop, None)
    for child in description.findall(prop):
        description.remove(child)
    element = ET.SubElement(description, prop)
    if kind is None:
        element.text = value
        return
    container = ET.SubElement(element, _q("rdf", kind))
    attrs = {_XML_LANG: "x-default"} if kind == "Alt" else {}
    ET.SubElement(container, _q("rdf", "li"), attrs).text = value


def _new_document() -> ET.ElementTree:
    root = ET.Element(_q("x", "xmpmeta"), {_q("x", "xmptk"): "YAMM"})
    rdf = ET.SubElement(root, _q("rdf", "RDF"))
    ET.SubElement(rdf, _q("rdf", "Description"), {_q("rdf", "about"): ""})
    return ET.ElementTree(root)


def _register_namespaces(raw: bytes) -> None:
    """Keep the prefixes of an existing file (ElementTree would rename them ns0, ns1 …)."""
    for prefix, uri in _KNOWN_PREFIXES.items():
        ET.register_namespace(prefix, uri)
    for _, (prefix, uri) in ET.iterparse(BytesIO(raw), events=("start-ns",)):
        if prefix and not prefix.startswith("ns"):
            ET.register_namespace(prefix, uri)


def render_sidecar(meta: XmpMetadata, existing: bytes | None = None) -> bytes:
    """Return the sidecar content, merged into ``existing`` if given."""
    _register_namespaces(existing or b"<x/>")
    tree = ET.ElementTree(ET.fromstring(existing)) if existing else _new_document()
    description = tree.find(f".//{_q('rdf', 'Description')}")
    if description is None:  # unusual file: add a description of our own
        rdf = tree.find(f".//{_q('rdf', 'RDF')}")
        if rdf is None:
            raise ValueError("no rdf:RDF element in the existing sidecar")
        description = ET.SubElement(rdf, _q("rdf", "Description"), {_q("rdf", "about"): ""})
    _apply(description, meta)
    ET.indent(tree, space=" ")
    out = BytesIO()
    tree.write(out, encoding="UTF-8", xml_declaration=True)
    return out.getvalue() + b"\n"


def write_sidecar(image: Path, meta: XmpMetadata) -> Path:
    """Write (or merge into) ``image.jpg.xmp`` atomically; return its path (blocking)."""
    target = sidecar_path(image)
    existing = target.read_bytes() if target.is_file() else None
    content = render_sidecar(meta, existing)
    tmp = target.with_name(f".{target.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        tmp.write_bytes(content)
        tmp.replace(target)
    finally:
        tmp.unlink(missing_ok=True)
    return target


# --- reading ---------------------------------------------------------------------------


def _values(description: ET.Element, prop: str) -> list[str]:
    """Return a property given as attribute, simple element or rdf container."""
    if (attr := description.get(prop)) is not None:
        return [attr]
    element = description.find(prop)
    if element is None:
        return []
    items = element.findall(f".//{_q('rdf', 'li')}")
    if items:
        return [li.text.strip() for li in items if li.text and li.text.strip()]
    return [element.text.strip()] if element.text and element.text.strip() else []


def parse_sidecar(content: bytes) -> XmpMetadata:
    """Read rating, reject, color labels, tags and description from sidecar ``content``."""
    root = ET.fromstring(content)
    rating, labels, tags = 0, set[int](), list[str]()
    texts: dict[str, str] = {}
    location: GeoPoint | None = None
    for description in root.iter(_q("rdf", "Description")):
        location = location or _location(description)
        for raw in _values(description, _q("xmp", "Rating")):
            try:
                rating = int(float(raw))
            except ValueError:
                continue
        labels.update(
            int(v) for v in _values(description, _q("darktable", "colorlabels")) if v.isdigit()
        )
        labels.update(
            LABEL_NAMES.index(v.capitalize())
            for v in _values(description, _q("xmp", "Label"))
            if v.capitalize() in LABEL_NAMES
        )
        tags += _values(description, _q("lr", "hierarchicalSubject")) or [
            v.replace("/", "|") for v in _values(description, _q("digiKam", "TagsList"))
        ] or _values(description, _q("dc", "subject"))  # fmt: skip
        for prefix, name in _TEXT_PROPS:
            if name not in texts and (found := _values(description, _q(prefix, name))):
                texts[name] = ", ".join(found)
    return XmpMetadata(
        rating=min(max(rating, 0), 5),
        rejected=rating == _REJECTED,
        color_labels=tuple(sorted(label for label in labels if 0 <= label < len(LABEL_NAMES))),
        tags=tuple(dict.fromkeys(t.strip("|") for t in tags if t.strip("|"))),
        location=location,
        **texts,
    )


def read_sidecar(image: Path) -> XmpMetadata | None:
    """Return the metadata of the first existing sidecar of ``image`` (blocking)."""
    for candidate in _candidates(image):
        if candidate.is_file():
            try:
                return parse_sidecar(candidate.read_bytes())
            except ET.ParseError:
                return None
    return None
