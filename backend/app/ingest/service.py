"""Upload flow, M1 flows 02 -> 1 Q-LLM -> 03 -> D1 (R4, C-16, C-08). Owner: Kareem.

    checks (backend) -> uploads row 'pending' -> worker (parse + Q-LLM) -> re-validate
    -> syllabi row + 'parsed'   |   'failed' on any problem

All DB work runs as `ingest_writer` with app.current_student_id set from the caller's verified
identity. The owner column is written as app.current_student() inside SQL, so the owner can only
ever be the authenticated student (RLS WITH CHECK enforces it again).
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from .. import db
from ..security.tokens import mint_upload_token, verify_upload_token
from .checks import UploadRejected, decode_upload
from .worker_client import Outcome
from .worker_client import extract as worker_extract

__all__ = ["UploadRejected", "UploadView", "handle_upload", "list_uploads"]

Extractor = Callable[[bytes, frozenset[str]], Outcome]


@dataclass(frozen=True)
class UploadView:
    upload_id: str
    filename: str
    status: str
    created_at: datetime
    extraction: dict[str, Any] | None
    code: str | None = None     # why it failed (fixed code), never content

    def to_json(self) -> dict[str, Any]:
        return {"upload_id": self.upload_id, "filename": self.filename, "status": self.status,
                "created_at": self.created_at.isoformat(), "extraction": self.extraction,
                **({"code": self.code} if self.code else {})}


def _index(syllabus_id: str) -> None:
    from ..indexer.runtime import index_new_syllabus   # lazy: loading the model is heavy
    index_new_syllabus(syllabus_id)


def handle_upload(student_id: str, filename: str, content_b64: str, *,
                  extractor: Extractor = worker_extract, connect=db.connect,
                  on_parsed: Callable[[str], None] = _index) -> UploadView:
    """student_id MUST come from the verified token (invariant 3). Raises UploadRejected."""
    name, data = decode_upload(filename, content_b64)
    # OBO token (C-04, §6.7): issued for exactly these bytes and this student, single use, 5 min.
    # The D1 owner below comes from verifying it, not from the argument passed down the call chain.
    digest = hashlib.sha256(data).hexdigest()
    obo = mint_upload_token(student_id=student_id, content_sha256=digest)

    with connect("ingest_writer", student_id=student_id) as conn:
        upload_id, created_at = conn.execute(
            "INSERT INTO uploads (owner_student_id, filename) VALUES (app.current_student(), %s) "
            "RETURNING upload_id::text, created_at", (name,)).fetchone()
        topics = frozenset(r[0] for r in conn.execute("SELECT topic_id FROM topics"))

    # Outside any transaction: the worker can take a while and must not hold DB locks.
    outcome = extractor(data, topics)

    if outcome.extraction is not None:
        e = outcome.extraction
        owner = verify_upload_token(obo, content_sha256=digest)
        with connect("ingest_writer", student_id=owner) as conn:
            (syllabus_id,) = conn.execute(
                "INSERT INTO syllabi (upload_id, owner_student_id, course_code, credit_hours, "
                "topics_covered, match_confidence) VALUES (%s, app.current_student(), %s, %s, %s, %s) "
                "RETURNING syllabus_id::text",
                (upload_id, e.course_code, e.credit_hours, list(e.topics_covered), e.match_confidence)).fetchone()
            conn.execute("UPDATE uploads SET status = 'parsed' WHERE upload_id = %s", (upload_id,))
        on_parsed(syllabus_id)   # after the commit, so the indexer (another role) can read the new row
        return UploadView(upload_id, name, "parsed", created_at, e.model_dump())

    with connect("ingest_writer", student_id=student_id) as conn:
        conn.execute("UPDATE uploads SET status = 'failed' WHERE upload_id = %s", (upload_id,))
    return UploadView(upload_id, name, "failed", created_at, None, outcome.code)


def list_uploads(student_id: str, *, connect=db.connect) -> list[UploadView]:
    with connect("ingest_writer", student_id=student_id) as conn:
        rows = conn.execute(
            "SELECT u.upload_id::text, u.filename, u.status, u.created_at, s.course_code, "
            "       s.credit_hours::float, s.topics_covered, s.match_confidence::float "
            "  FROM uploads u LEFT JOIN syllabi s USING (upload_id) "
            " ORDER BY u.created_at DESC LIMIT 50").fetchall()
    return [UploadView(uid, fname, status, created,
                       None if code is None else {"course_code": code, "credit_hours": hours,
                                                  "topics_covered": topics, "match_confidence": conf})
            for uid, fname, status, created, code, hours, topics, conf in rows]
