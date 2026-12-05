"""Rebuild the whole index:  python -m app.indexer   (inside the backend container; `make index`)."""

import json
import logging

from .embedder import Embedder
from .indexer import reindex_all

logging.basicConfig(level=logging.INFO)
print(json.dumps(reindex_all(Embedder())))
