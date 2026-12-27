"""The UI's catalog filter (:class:`FilterIn`): conversion and a readable description.

Shared by the catalog (exports) and the duplicate finder, whose scans compare exactly
the images a filter selects.
"""

from collections.abc import Callable
from datetime import timedelta

from yamm.apps.thumbnail_viewer.catalog import ImageFilter, MissingMode, RatingOp
from yamm.apps.thumbnail_viewer.schemas import FilterIn

#: Darktable colour labels in UI order (index = ``color_labels.color``)
COLOR_NAMES = ("Rot", "Gelb", "Grün", "Blau", "Lila")
_RATING_OPS = {"ge": "≥", "eq": "=", "le": "≤"}


def to_filter(f: FilterIn) -> ImageFilter:
    """Convert the UI filter into the catalog's :class:`ImageFilter`."""
    return ImageFilter(
        tags=tuple(f.tags),
        match_all=f.match == "all",
        include_children=f.children,
        exclude_tags=tuple(f.exclude_tags),
        artists=tuple(f.artists),
        works=tuple(f.works),
        untagged_only=f.untagged,
        min_rating=f.min_rating,
        rating_op=RatingOp(f.rating_op),
        include_rejected=f.rejected,
        only_rejected=f.rejected_only,
        color_labels=tuple(f.colors),
        colors_match_all=f.color_match == "all",
        filename=f.filename,
        size_from=f.size_from,
        size_to=f.size_to,
        folder=f.folder,
        folders=tuple(f.folders),
        recursive=f.recursive,
        taken_from=f.taken_from,
        taken_to=f.taken_to,
        missing=MissingMode(f.missing),
        damaged_only=f.damaged,
        variants_only=f.variants,
        media_type=f.media,
        extension=f.extension,
        prompt_text=f.prompt,
        prompt_hash=f.prompt_hash,
        has_prompt=f.has_prompt,
        has_suggestion=f.has_suggestion,
        prompt_model=f.prompt_model,
        prompt_sampler=f.prompt_sampler,
        steps_from=f.steps_from,
        steps_to=f.steps_to,
        cfg_from=f.cfg_from,
        cfg_to=f.cfg_to,
        paths=tuple(f.paths),
        camera=f.camera,
        lens=f.lens,
        focal_from=f.focal_from,
        focal_to=f.focal_to,
        aperture_from=f.aperture_from,
        aperture_to=f.aperture_to,
        iso_from=f.iso_from,
        iso_to=f.iso_to,
        exposure_from=f.exposure_from,
        exposure_to=f.exposure_to,
        stack_series=f.stack,
        series_id=f.series_id,
        cluster_id=f.cluster_id,
        collection_id=f.collection_id,
        variant_group_id=f.variant_group_id,
    )


def _number(value: float) -> str:
    return f"{value:g}"


def _bytes(value: float) -> str:
    """Write a file size with its unit: ``50 MB``, ``1.5 GB``."""
    units = ["B", "KB", "MB", "GB", "TB"]
    while value >= 1024 and len(units) > 1:
        value /= 1024
        units.pop(0)
    return f"{round(value, 2):g} {units[0]}"


def _exposure(seconds: float) -> str:
    """Write an exposure time like a camera: ``1/250 s`` or ``2 s``."""
    if 0 < seconds < 1:
        return f"1/{round(1 / seconds)} s"
    return f"{seconds:g} s"


def _range(low: float | None, high: float | None, show: Callable[[float], str]) -> str:
    if low is None:
        return f"≤ {show(high)}" if high is not None else ""
    return f"{show(low)} – {show(high)}" if high is not None else f"≥ {show(low)}"


def _shot_ranges(f: FilterIn) -> list[str]:
    """Describe the shot ranges that are set, e.g. ``Brennweite: 24 – 70 mm``."""
    parts = []
    for label, low, high, show in (
        ("Brennweite", f.focal_from, f.focal_to, lambda v: f"{v:g} mm"),
        ("Blende", f.aperture_from, f.aperture_to, lambda v: f"f/{v:g}"),
        ("ISO", f.iso_from, f.iso_to, _number),
        ("Belichtung", f.exposure_from, f.exposure_to, _exposure),
    ):
        if low is not None or high is not None:
            parts.append(f"{label}: {_range(low, high, show)}")
    return parts


def describe_filter(f: FilterIn) -> str:
    """Describe a filter, e.g. ``Katalog: /pics · Tags: a + b · ★ ≥ 3 · Kamera: X``.

    Only parts that narrow the selection are named (defaults are left out).
    """
    if f.folders:
        folder = f.folders[0] if len(f.folders) == 1 else f"{len(f.folders)} Ordner"
    else:
        folder = f.folder or "alle Ordner"
    if (f.folder or f.folders) and not f.recursive:
        folder += " (ohne Unterordner)"
    parts = [f"Katalog: {folder}"]
    if f.artists:
        parts.append(f"Artist: {' | '.join(p.partition('|')[2] for p in f.artists)}")
    if f.works:
        parts.append(f"Werk/Figur: {' | '.join(p.rpartition('|')[2] for p in f.works)}")
    if f.untagged:
        parts.append("ohne Tags")
    elif f.tags:
        parts.append(f"Tags: {(' + ' if f.match == 'all' else ' | ').join(f.tags)}")
    if f.exclude_tags and not f.untagged:
        parts.append(f"ohne Tag: {', '.join(f.exclude_tags)}")
    if f.min_rating or f.rating_op == "eq":
        parts.append(f"★ {_RATING_OPS[f.rating_op]} {f.min_rating}")
    if f.rejected_only:
        parts.append("nur abgelehnte")
    elif f.rejected:
        parts.append("mit abgelehnten")
    if f.colors:
        names = [COLOR_NAMES[c] if 0 <= c < len(COLOR_NAMES) else str(c) for c in f.colors]
        parts.append(f"Farben: {(' + ' if f.color_match == 'all' else ' | ').join(names)}")
    if f.filename:
        parts.append(f"Datei: {f.filename}")
    if f.size_from is not None or f.size_to is not None:
        parts.append(f"Dateigröße: {_range(f.size_from, f.size_to, _bytes)}")
    if f.taken_from or f.taken_to:
        start = f.taken_from.date().isoformat() if f.taken_from else "…"
        # taken_to is exclusive (the day after the last one)
        end = (f.taken_to - timedelta(days=1)).date().isoformat() if f.taken_to else "…"
        parts.append(f"Datum: {start} – {end}")
    if f.camera:
        parts.append(f"Kamera: {f.camera}")
    if f.lens:
        parts.append(f"Objektiv: {f.lens}")
    parts.extend(_shot_ranges(f))
    if f.prompt:
        parts.append(f"Prompt: {f.prompt}")
    if f.prompt_hash:
        parts.append("gleicher Prompt")
    if f.has_prompt is not None:
        parts.append("mit Prompt" if f.has_prompt else "ohne Prompt")
    if f.has_suggestion is not None:
        parts.append("mit alternativem Prompt" if f.has_suggestion else "ohne alternativen Prompt")
    if f.prompt_model:
        parts.append(f"Modell: {f.prompt_model}")
    if f.prompt_sampler:
        parts.append(f"Sampler: {f.prompt_sampler}")
    if f.steps_from is not None or f.steps_to is not None:
        parts.append(f"Steps: {_range(f.steps_from, f.steps_to, _number)}")
    if f.cfg_from is not None or f.cfg_to is not None:
        parts.append(f"CFG: {_range(f.cfg_from, f.cfg_to, _number)}")
    if f.paths:
        parts.append(f"{len(f.paths)} bestimmte Dateien")
    if f.missing == "only":
        parts.append("nur fehlende")
    if f.damaged:
        parts.append("nur beschädigte")
    if f.variants:
        parts.append("nur Varianten")
    if f.media:
        parts.append(
            {
                "video": "nur Videos",
                "pdf": "nur PDFs",
                "raw": "nur RAW",
                "convert": "Videos zum Umwandeln",
            }.get(f.media, "nur Bilder")
        )
    if f.extension:
        parts.append(f"Endung .{f.extension}")
    if f.cluster_id is not None:
        parts.append("ein Thema")
    if f.collection_id is not None:
        parts.append("ein Album")
    if f.variant_group_id is not None:
        parts.append("eine Variantengruppe")
    if f.series_id is not None:
        parts.append("eine Serie")
    elif f.stack and f.collection_id is None:
        parts.append("Serien: nur ein Bild")
    return " · ".join(parts)
