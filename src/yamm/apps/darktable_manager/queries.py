"""SQL queries against Darktable's SQLite databases (schema of Darktable 5.x).

``library.db`` holds images, film rolls, tag assignments and color labels; ``data.db``
holds the tag names. ``data.db`` is attached as schema ``data``.
"""

FILM_ROLLS = """
SELECT id, folder
FROM film_rolls
ORDER BY id
"""

#: ``meta_data.key`` of Darktable's metadata editor fields (``dt_metadata_t``).
META_KEYS = {"creator": 0, "publisher": 1, "title": 2, "description": 3, "rights": 4, "notes": 5}

_META = ",\n       ".join(
    f"(SELECT m.value FROM meta_data AS m WHERE m.id = i.id AND m.key = {key}) AS {name}"
    for name, key in META_KEYS.items()
)

#: ``flags & 7`` is the star rating (6 = legacy "rejected"), ``flags & 8`` the reject flag.
#: Timestamps are GTimeSpan values: microseconds since 0001-01-01 (local time).
#: Camera, model and lens names live in their own tables; 0 means "unknown".
#: ``group_id`` is the id of the group's leader (the image itself when not grouped).
IMAGES = f"""
SELECT i.id, i.film_id, i.filename, i.version, f.folder,
       i.width, i.height, i.datetime_taken, i.import_timestamp, i.change_timestamp,
       i.flags,
       (SELECT group_concat(c.color) FROM color_labels AS c WHERE c.imgid = i.id) AS colors,
       mk.name, md.name, ln.name, i.exposure, i.aperture, i.iso, i.focal_length,
       i.group_id, i.latitude, i.longitude, i.altitude,
       {_META}
FROM images AS i
JOIN film_rolls AS f ON f.id = i.film_id
LEFT JOIN makers AS mk ON mk.id = i.maker_id
LEFT JOIN models AS md ON md.id = i.model_id
LEFT JOIN lens AS ln ON ln.id = i.lens_id
ORDER BY i.id
"""

#: Darktable's internal tags (``darktable|format|jpg`` …) are excluded by the caller.
TAGS = """
SELECT id, name, synonyms
FROM data.tags
ORDER BY name
"""

IMAGE_TAGS = """
SELECT imgid, tagid
FROM tagged_images
ORDER BY imgid, tagid
"""

TAG_USAGE = """
SELECT tagid, count(*) AS images
FROM tagged_images
GROUP BY tagid
"""

#: tag assignments in total and those whose tag is missing in data.db
TAG_LINK_PAIRING = """
SELECT count(*), count(*) FILTER (WHERE t.id IS NULL)
FROM tagged_images ti
LEFT JOIN data.tags t ON t.id = ti.tagid
"""

SCHEMA_VERSION = "SELECT value FROM db_info WHERE key = 'version'"
