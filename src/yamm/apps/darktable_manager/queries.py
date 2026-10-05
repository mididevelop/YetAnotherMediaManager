"""SQL queries against Darktable's SQLite databases (schema of Darktable 5.x).

``library.db`` holds images, film rolls, tag assignments and color labels; ``data.db``
holds the tag names. ``data.db`` is attached as schema ``data``.
"""

FILM_ROLLS = """
SELECT id, folder
FROM film_rolls
ORDER BY id
"""

#: ``flags & 7`` is the star rating (6 = legacy "rejected"), ``flags & 8`` the reject flag.
#: Timestamps are GTimeSpan values: microseconds since 0001-01-01 (local time).
IMAGES = """
SELECT i.id, i.film_id, i.filename, i.version, f.folder,
       i.width, i.height, i.datetime_taken, i.import_timestamp, i.change_timestamp,
       i.flags,
       (SELECT group_concat(c.color) FROM color_labels AS c WHERE c.imgid = i.id) AS colors
FROM images AS i
JOIN film_rolls AS f ON f.id = i.film_id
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

SCHEMA_VERSION = "SELECT value FROM db_info WHERE key = 'version'"
