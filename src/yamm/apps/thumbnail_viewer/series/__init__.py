"""Series of nearly equal images: burst shots of a camera and batches of AI images.

A series is a ``catalog_series`` row; its images point to it (``series_id``) and keep
their place (``series_pos``). The grid shows a series as one stack with its cover
image, the duplicate scan compares only that image (see ``ImageFilter.stack_series``).

Series are made by hand from a selection, taken over from Darktable groups, or found by
:func:`detect_series`, which only proposes them:

* images with a prompt (AI): one prompt text, model and size generated shortly after
  each other is a *batch* (the seeds differ); one seed and model with changed prompts
  is a *variation*. Ordered by creation time, then seed.
* images with a camera: same camera and folder, seconds apart (a burst); a stored
  embedding (duplicate analysis) may split a burst where the picture changes.
* other images: same folder, close in time *and* in look (embeddings required).

Modules: :mod:`.detection` (proposals), :mod:`.editing` (changes) and :mod:`.overview`
(the list of all series); everything is importable from the package.
"""

from yamm.apps.thumbnail_viewer.series.common import (
    SeriesError,
    natural_key,
)
from yamm.apps.thumbnail_viewer.series.detection import (
    MAX_DETECT_IMAGES,
    Candidate,
    Detection,
    DetectOptions,
    Proposal,
    candidates,
    cosine_distance,
    detect_series,
    propose_ai,
    propose_by_time,
    time_runs,
)
from yamm.apps.thumbnail_viewer.series.editing import (
    SeriesInfo,
    add_to_series,
    apply_proposals,
    change_series,
    create_series,
    dissolve_series,
    expand_stacks,
    get_series,
    leave_series,
    move_in_series,
    prune_series,
    series_from_folder,
    series_of_images,
    split_series,
)
from yamm.apps.thumbnail_viewer.series.overview import (
    REPAIRABLE_ISSUES,
    SERIES_ISSUES,
    SERIES_SORTS,
    SeriesPage,
    SeriesSummary,
    dissolve_many,
    list_series,
    merge_series,
    repair_series,
    series_issue_counts,
)

__all__ = [
    "Candidate",
    "DetectOptions",
    "Detection",
    "MAX_DETECT_IMAGES",
    "Proposal",
    "REPAIRABLE_ISSUES",
    "SERIES_ISSUES",
    "SERIES_SORTS",
    "SeriesError",
    "SeriesInfo",
    "SeriesPage",
    "SeriesSummary",
    "add_to_series",
    "apply_proposals",
    "candidates",
    "change_series",
    "cosine_distance",
    "create_series",
    "detect_series",
    "dissolve_many",
    "dissolve_series",
    "expand_stacks",
    "get_series",
    "leave_series",
    "list_series",
    "merge_series",
    "move_in_series",
    "natural_key",
    "propose_ai",
    "propose_by_time",
    "prune_series",
    "repair_series",
    "series_from_folder",
    "series_issue_counts",
    "series_of_images",
    "split_series",
    "time_runs",
]
