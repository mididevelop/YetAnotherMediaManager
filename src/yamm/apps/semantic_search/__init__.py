"""Semantic search: find catalog images by a description of their content.

A SigLIP 2 model (``clip`` extra) turns images and texts into vectors of one space; the
image vectors are stored per catalog image in ``image_clip_embeddings`` (pgvector) by a
background analysis, a search query is encoded on the fly and compared by cosine
distance. Like the duplicate finder, the module provides the service, the analysis job
and its router (``/api/search``); the thumbnail viewer hosts them.
"""
