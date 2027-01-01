"""Catalog types and the features each one offers (``specs/katalogtyp.md``).

A catalog's type (``catalog_info.kind``) decides which features it offers: one of
generated images has prompts, folder splitting and upscaled videos, one of digital art
folder splitting, tags from file and folder names and upscaled videos but no prompts, a
photo catalog EXIF filters, RAW files and the map of where images were taken, a mixed
one everything but upscaled videos. Only generated and mixed catalogs use the
vision-language model (captions, tag proposals, topic names, prompt conversion). The
type only hides and refuses, it deletes nothing.

Code asks for a :class:`Feature` through :func:`has_feature`, never for the type itself;
which type has which feature is written down only here.
"""

from collections.abc import Mapping
from enum import StrEnum
from typing import Final, Protocol


class CatalogKind(StrEnum):
    """What a catalog holds."""

    GENERATIVE = "generative"
    DIGITAL_ART = "digital_art"
    PHOTO = "photo"
    MIXED = "mixed"


class Feature(StrEnum):
    """A feature a catalog type offers or not."""

    PROMPTS = "prompts"
    FOLDER_SPLIT = "folder_split"
    GIFJOIN = "gifjoin"
    EXIF_FILTERS = "exif_filters"
    RAW = "raw"
    NAME_TAGS = "name_tags"
    #: upscale small videos with Video2X (``specs/videoskalierung.md``)
    VIDEO_UPSCALE = "video_upscale"
    #: the vision-language model: captions, tag proposals, topic names, prompt
    #: conversion (too weak for images without a prompt, ``specs/katalogtyp.md``)
    CAPTIONER = "captioner"
    #: where images were taken: map, place names, set by hand (``specs/gps.md``)
    GPS = "gps"
    #: portrait, landscape or square as a sign on the tiles of the catalog
    ORIENTATION = "orientation"


#: the type of a new catalog and of one not migrated to ``catalog_info.kind`` yet
DEFAULT_KIND: Final = CatalogKind.MIXED

FEATURES: Final[Mapping[CatalogKind, frozenset[Feature]]] = {
    CatalogKind.GENERATIVE: frozenset(
        {
            Feature.PROMPTS,
            Feature.FOLDER_SPLIT,
            Feature.GIFJOIN,
            Feature.VIDEO_UPSCALE,
            Feature.CAPTIONER,
            Feature.ORIENTATION,
        }
    ),
    CatalogKind.DIGITAL_ART: frozenset(
        # no prompts: digital art is not generated (and the image model is too weak for it)
        {Feature.FOLDER_SPLIT, Feature.GIFJOIN, Feature.NAME_TAGS, Feature.VIDEO_UPSCALE}
    ),
    CatalogKind.PHOTO: frozenset({Feature.EXIF_FILTERS, Feature.RAW, Feature.GPS}),
    # videos of a mixed catalog may come from a phone or camera: they are not upscaled
    CatalogKind.MIXED: frozenset(Feature) - {Feature.VIDEO_UPSCALE},
}


class HasKind(Protocol):
    """Anything that knows its catalog type (e.g. :class:`yamm.shared.catalogs.Catalog`)."""

    @property
    def kind(self) -> CatalogKind:
        """Return the catalog type."""
        ...


class UnknownKindError(ValueError):
    """A value that is no catalog type."""


def parse_kind(value: str) -> CatalogKind:
    """Return the catalog type called ``value``; raise :class:`UnknownKindError` otherwise."""
    try:
        return CatalogKind(value.strip().lower())
    except ValueError:
        kinds = ", ".join(CatalogKind)
        raise UnknownKindError(f"unknown catalog type {value!r} (types: {kinds})") from None


def features_of(kind: CatalogKind) -> frozenset[Feature]:
    """Return the features a catalog of type ``kind`` offers."""
    return FEATURES[kind]


def has_feature(catalog: HasKind, feature: Feature) -> bool:
    """Whether ``catalog`` offers ``feature`` (by its type)."""
    return feature in features_of(catalog.kind)


#: how messages and the UI name the catalog types
KIND_LABELS: Final[Mapping[CatalogKind, str]] = {
    CatalogKind.GENERATIVE: "KI-Bilder",
    CatalogKind.DIGITAL_ART: "Digital Art",
    CatalogKind.PHOTO: "Fotografie",
    CatalogKind.MIXED: "Gemischt",
}


def refusal(name: str, kind: CatalogKind, feature: Feature) -> str:
    """Return why catalog ``name`` of type ``kind`` refuses ``feature``."""
    return f"catalog {name!r} ({KIND_LABELS[kind]}) does not offer {feature} (catalog type)"
