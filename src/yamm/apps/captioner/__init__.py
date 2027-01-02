"""Image captioner: titles and descriptions of catalog images by a vision-language model.

A small VLM (default Qwen3-VL 2B, ``clip`` extra) looks at each image and writes a short
title and one or two sentences; for generated images the linked prompt can serve as a
hint. The texts go into the catalog's ``title``/``description`` fields (and from there
into the XMP and JSON exports). It runs in a background job of its own queue, on the
CPU or on the GPU of the upscale agent; the module provides the service, the job and its
router (``/api/captions``), the thumbnail viewer hosts them.
"""
