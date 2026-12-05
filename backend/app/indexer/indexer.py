"""Indexer (M1 process 3; flows 04/07 -> 08 -> D3). Owner: Kareem.

Builds the D3 vector index from two stores, as the `indexer` role:
  D2 catalog  -> one chunk per course,  source='catalog',  owner NULL
  D1 syllabi  -> one chunk per syllabus, source='syllabus', owner = syllabi.owner_student_id

`source` and owner come from WHICH TABLE the row was read from, never from its content
(invariant 7, T-07). A syllabus can't become a catalog chunk however it is titled, and the DB
CHECK (source='catalog') = (owner IS NULL) backs that up.

Syllabus chunks are built only from the four schema-validated fields in D1 (course code,
credit hours, topic IDs -> our own topic labels, confidence). Raw syllabus text never exists
outside the quarantined worker, so it can't reach the index (invariant 4).
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Protocol

import numpy as np

from .. import db

log = logging.getLogger("uniguide.indexer")
MAX_CONTENT = 2000   # chunks.content CHECK


class Embeds(Protocol):
    def embed(self, texts: list[str], *, query: bool = False) -> np.ndarray: ...


def to_pgvector(v: np.ndarray) -> str:
    return "[" + ",".join(f"{x:.7f}" for x in v.tolist()) + "]"


def catalog_text(code: str, title: str, credits: int, description: str) -> str:
    unit = "credit" if credits == 1 else "credits"
    return f"{code} {title} ({credits} {unit}). {description}"[:MAX_CONTENT]


def syllabus_text(course_code: str, credit_hours: float, topic_labels: Sequence[str], confidence: float) -> str:
    topics = "; ".join(topic_labels) or "none recognised"
    return (f"Uploaded external syllabus {course_code}, {credit_hours:g} credit hours. "
            f"Topics covered: {topics}. Match confidence {confidence:.2f}.")[:MAX_CONTENT]


def _insert(conn, source: str, rows: list[tuple[str | None, str, str]], embedder: Embeds) -> int:
    """rows: (owner_student_id, ref_id, content). source is a fixed literal chosen by the caller."""
    if not rows:
        return 0
    vectors = embedder.embed([content for _, _, content in rows])
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO chunks (source, owner_student_id, ref_id, content, embedding) "
            "VALUES (%s, %s, %s, %s, %s::vector)",
            [(source, owner, ref, content, to_pgvector(vec)) for (owner, ref, content), vec in zip(rows, vectors)])
    return len(rows)


def reindex_catalog(embedder: Embeds, *, connect=db.connect) -> int:
    """Rebuild every catalog chunk in one transaction (readers see the old or the new set, never half)."""
    with connect("indexer") as conn:
        courses = conn.execute(
            "SELECT course_code, title, credits, description FROM courses ORDER BY course_code").fetchall()
        conn.execute("DELETE FROM chunks WHERE source = 'catalog'")
        return _insert(conn, "catalog", [(None, c, catalog_text(c, t, cr, d)) for c, t, cr, d in courses], embedder)


def _syllabus_rows(conn, where: str = "", params: tuple = ()) -> list[tuple[str, str, str]]:
    labels = dict(conn.execute("SELECT topic_id, label FROM topics").fetchall())
    rows = conn.execute(
        "SELECT syllabus_id::text, owner_student_id, course_code, credit_hours::float, topics_covered, "
        f"match_confidence::float FROM syllabi {where} ORDER BY syllabus_id", params).fetchall()
    return [(owner, sid, syllabus_text(code, hours, [labels[t] for t in topics if t in labels], conf))
            for sid, owner, code, hours, topics, conf in rows]


def index_syllabus(syllabus_id: str, embedder: Embeds, *, connect=db.connect) -> int:
    """(Re)index one syllabus right after the upload path stores it."""
    with connect("indexer") as conn:
        conn.execute("DELETE FROM chunks WHERE source = 'syllabus' AND ref_id = %s", (syllabus_id,))
        return _insert(conn, "syllabus", _syllabus_rows(conn, "WHERE syllabus_id = %s", (int(syllabus_id),)), embedder)


def reindex_all(embedder: Embeds, *, connect=db.connect) -> dict[str, int]:
    n_catalog = reindex_catalog(embedder, connect=connect)
    with connect("indexer") as conn:
        conn.execute("DELETE FROM chunks WHERE source = 'syllabus'")
        n_syllabus = _insert(conn, "syllabus", _syllabus_rows(conn), embedder)
    log.info("index rebuilt: %d catalog, %d syllabus chunks", n_catalog, n_syllabus)
    return {"catalog": n_catalog, "syllabus": n_syllabus}
