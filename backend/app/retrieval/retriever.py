"""retrieve(query, student_id) -> at most 5 chunks (contract 7; invariant 7; C-04 for T-06). Owner: Kareem.

The student filter lives INSIDE the vector query, twice:
  1. row-level security on the `retriever` role: source = 'catalog' OR owner = app.current_student()
  2. the same condition written into the SQL below (defence in depth: still filtered if RLS were
     ever switched off by mistake)
Both read the student from the DB session setting, which comes from the verified token. The
caller passes nothing but the query text and that ID, so it can't widen, loosen or skip the filter.
Results are tagged with their stored `source`, so 4.1 can mark the turn tainted when a
syllabus chunk is in context (invariant 5).
"""

from __future__ import annotations

from ..contracts.retrieval import TOP_K, Chunk
from .. import db
from ..indexer.indexer import Embeds, to_pgvector

MAX_QUERY_CHARS = 2000
EF_SEARCH = 100   # HNSW candidate list; larger than the default 40 so filtering rarely leaves < 5 rows

SQL = """
SELECT chunk_id, source, ref_id, content
  FROM chunks
 WHERE (source = 'catalog' OR owner_student_id = app.current_student())
 ORDER BY embedding <=> %s::vector
 LIMIT %s
"""


class PgRetriever:
    def __init__(self, embedder: Embeds, *, connect=db.connect) -> None:
        self._embedder = embedder
        self._connect = connect

    def retrieve(self, query: str, student_id: str) -> list[Chunk]:
        query = (query or "").strip()[:MAX_QUERY_CHARS]
        if not query:
            return []
        vector = to_pgvector(self._embedder.embed([query], query=True)[0])
        with self._connect("retriever", student_id=student_id) as conn:
            conn.execute(f"SET LOCAL hnsw.ef_search = {EF_SEARCH}")
            rows = conn.execute(SQL, (vector, TOP_K)).fetchall()
        return [Chunk(chunk_id=cid, source=src, ref_id=ref, content=content) for cid, src, ref, content in rows]
