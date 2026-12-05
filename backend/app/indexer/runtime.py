"""One shared, hash-verified embedder per backend process (loading it reads ~130 MB)."""

from __future__ import annotations

import logging
from functools import lru_cache

from .embedder import Embedder
from .indexer import index_syllabus

log = logging.getLogger("uniguide.indexer")


@lru_cache(maxsize=1)
def get_embedder() -> Embedder:
    return Embedder()


def index_new_syllabus(syllabus_id: str) -> None:
    """Called by the upload path after D1 is written. Best effort: if it fails, the upload is still
    stored and `make index` (python -m app.indexer) rebuilds the index from D1 + D2."""
    try:
        index_syllabus(syllabus_id, get_embedder())
    except Exception:
        log.exception("indexing syllabus %s failed", syllabus_id)
