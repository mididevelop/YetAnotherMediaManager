from pathlib import Path

import pytest

from yamm.apps.thumbnail_viewer.xmp import (
    XmpMetadata,
    parse_sidecar,
    read_sidecar,
    render_sidecar,
    sidecar_path,
    write_sidecar,
)
from yamm.shared.geo import GeoPoint

DARKTABLE_SIDECAR = b"""<?xml version="1.0" encoding="UTF-8"?>
<x:xmpmeta xmlns:x="adobe:ns:meta/" x:xmptk="XMP Core 4.4.0-Exiv2">
 <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
  <rdf:Description rdf:about=""
    xmlns:xmp="http://ns.adobe.com/xap/1.0/"
    xmlns:dc="http://purl.org/dc/elements/1.1/"
    xmlns:darktable="http://darktable.sf.net/"
    xmlns:lr="http://ns.adobe.com/lightroom/1.0/"
    xmp:Rating="2" darktable:history_end="1">
   <dc:subject><rdf:Bag><rdf:li>old</rdf:li></rdf:Bag></dc:subject>
   <lr:hierarchicalSubject><rdf:Bag>
     <rdf:li>darktable|format|jpg</rdf:li><rdf:li>Alt|Tag</rdf:li>
   </rdf:Bag></lr:hierarchicalSubject>
   <darktable:history><rdf:Seq>
     <rdf:li darktable:operation="exposure"/>
   </rdf:Seq></darktable:history>
  </rdf:Description>
 </rdf:RDF>
</x:xmpmeta>
"""


def test_round_trip_new_sidecar() -> None:
    meta = XmpMetadata(rating=4, color_labels=(3, 0), tags=("Places|City", "Beach"))
    content = render_sidecar(meta)
    assert b"<rdf:li>Places|City</rdf:li>" in content
    assert b"<rdf:li>Places/City</rdf:li>" in content  # digiKam
    assert b'xmp:Label="Red"' in content
    parsed = parse_sidecar(content)
    assert parsed == XmpMetadata(rating=4, color_labels=(0, 3), tags=("Beach", "Places|City"))


def test_rejected_is_rating_minus_one() -> None:
    content = render_sidecar(XmpMetadata(rating=3, rejected=True))
    assert b'xmp:Rating="-1"' in content
    assert parse_sidecar(content) == XmpMetadata(rating=0, rejected=True)


def test_merge_keeps_foreign_data() -> None:
    merged = render_sidecar(XmpMetadata(rating=5, tags=("Neu",)), DARKTABLE_SIDECAR)
    assert b"darktable:history_end" in merged and b'darktable:operation="exposure"' in merged
    assert b"Alt|Tag" not in merged and b">old<" not in merged  # managed fields replaced
    assert b"ns0:" not in merged  # prefixes kept
    assert parse_sidecar(merged) == XmpMetadata(rating=5, tags=("Neu",))


def test_parse_darktable_sidecar() -> None:
    meta = parse_sidecar(DARKTABLE_SIDECAR)
    assert (meta.rating, meta.tags) == (2, ("darktable|format|jpg", "Alt|Tag"))


def test_write_and_read_files(tmp_path: Path) -> None:
    image = tmp_path / "a.jpg"
    image.touch()
    assert read_sidecar(image) is None
    (tmp_path / "a.xmp").write_bytes(render_sidecar(XmpMetadata(rating=1)))  # Adobe naming
    assert read_sidecar(image) == XmpMetadata(rating=1)

    written = write_sidecar(image, XmpMetadata(rating=3, tags=("x",)))
    assert written == sidecar_path(image) == tmp_path / "a.jpg.xmp"
    assert read_sidecar(image) == XmpMetadata(rating=3, tags=("x",))  # a.jpg.xmp first
    assert sorted(p.name for p in tmp_path.iterdir()) == ["a.jpg", "a.jpg.xmp", "a.xmp"]


def test_description_is_written_only_when_given() -> None:
    first = render_sidecar(XmpMetadata(rating=2, description="a fox & <snow>"))
    assert parse_sidecar(first).description == "a fox & <snow>"
    assert b'xml:lang="x-default"' in first
    # without a description of its own, the one in the file is kept
    kept = render_sidecar(XmpMetadata(rating=3), first)
    assert parse_sidecar(kept) == XmpMetadata(rating=3, description="a fox & <snow>")
    replaced = render_sidecar(XmpMetadata(description="a lake"), kept)
    assert parse_sidecar(replaced).description == "a lake"
    assert replaced.count(b"dc:description") == 2  # one element: open + close tag


def test_descriptive_fields_round_trip_in_darktables_properties() -> None:
    meta = XmpMetadata(
        title="Sonnenuntergang",
        creator="Midi",
        publisher="YAMM",
        rights="© 2026 & mehr",
        notes="<intern>",
    )
    content = render_sidecar(meta)
    for prop in ("dc:title", "dc:creator", "dc:publisher", "dc:rights", "acdsee:notes"):
        assert prop.encode() in content
    assert parse_sidecar(content) == meta
    # fields without a value keep what the file has
    assert parse_sidecar(render_sidecar(XmpMetadata(title="Neu"), content)) == XmpMetadata(
        title="Neu", creator="Midi", publisher="YAMM", rights="© 2026 & mehr", notes="<intern>"
    )


def test_location_round_trip_and_merge() -> None:
    point = GeoPoint(48.137, -11.575, -3.5)
    content = render_sidecar(XmpMetadata(rating=2, location=point))
    assert b"48,8.22000000N" in content and b"11,34.50000000W" in content
    meta = parse_sidecar(content)
    assert meta.location is not None
    assert meta.location.latitude == pytest.approx(48.137)
    assert meta.location.longitude == pytest.approx(-11.575)
    assert meta.location.altitude == -3.5
    # without a position the file's own stays; a new one replaces it
    kept = parse_sidecar(render_sidecar(XmpMetadata(rating=3), content))
    assert kept.location == meta.location
    moved = parse_sidecar(render_sidecar(XmpMetadata(location=GeoPoint(1.5, 2.5)), content))
    assert moved.location == GeoPoint(1.5, 2.5)
    assert parse_sidecar(render_sidecar(XmpMetadata())).location is None
