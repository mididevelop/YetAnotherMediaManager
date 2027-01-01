"""Catalog types and their features (no database needed)."""

import pytest

from yamm.shared.catalog_profile import (
    FEATURES,
    CatalogKind,
    Feature,
    UnknownKindError,
    has_feature,
    parse_kind,
)
from yamm.shared.catalogs import Catalog

#: the table of ``specs/katalogtyp.md`` (section 3)
EXPECTED = {
    CatalogKind.GENERATIVE: {
        Feature.PROMPTS,
        Feature.FOLDER_SPLIT,
        Feature.GIFJOIN,
        Feature.VIDEO_UPSCALE,
        Feature.CAPTIONER,
        Feature.ORIENTATION,
    },
    CatalogKind.DIGITAL_ART: {
        Feature.FOLDER_SPLIT,
        Feature.GIFJOIN,
        Feature.NAME_TAGS,
        Feature.VIDEO_UPSCALE,
    },
    CatalogKind.PHOTO: {Feature.EXIF_FILTERS, Feature.RAW, Feature.GPS},
    CatalogKind.MIXED: set(Feature) - {Feature.VIDEO_UPSCALE},
}


@pytest.mark.parametrize("kind", list(CatalogKind))
@pytest.mark.parametrize("feature", list(Feature))
def test_every_kind_and_feature(kind: CatalogKind, feature: Feature) -> None:
    catalog = Catalog("yamm_x", "X", kind=kind)
    assert has_feature(catalog, feature) is (feature in EXPECTED[kind])
    assert (feature in catalog.features) is (feature in EXPECTED[kind])


def test_every_kind_has_its_features() -> None:
    assert set(FEATURES) == set(CatalogKind)
    assert FEATURES[CatalogKind.MIXED] == frozenset(Feature) - {Feature.VIDEO_UPSCALE}
    assert Catalog("yamm", "Standard").kind is CatalogKind.MIXED  # the default


def test_parse_kind() -> None:
    assert parse_kind("photo") is CatalogKind.PHOTO
    assert parse_kind(" Generative ") is CatalogKind.GENERATIVE
    assert parse_kind(CatalogKind.MIXED) is CatalogKind.MIXED
    with pytest.raises(UnknownKindError, match="unknown catalog type 'raw'.*photo"):
        parse_kind("raw")
