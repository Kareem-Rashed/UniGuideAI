"""Upload flow, M1 flows 02 -> 1 Q-LLM -> 03 -> D1 (R4, C-16, C-08). Owner: Kareem.

    checks (backend) -> uploads row 'pending' -> worker (parse + Q-LLM) -> re-validate
    -> syllabi row + 'parsed'   |   'failed' on any problem
    -> no course named: app_suggest_transfer() lists the closest NVTU courses (read only); the student
       confirms one with POST /v1/uploads/{id}/transfer -> request_transfer()
    -> course named or confirmed: app_evaluate_transfer(): transfer credit at >= 70% topic coverage AND >= 70% focus (010),
       otherwise a transfer_credit petition. The rules run in SQL; this code only reports and audits them.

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
from ..audit.writer import record as audit_record
from ..contracts.audit import AuditEvent
from ..contracts.errors import ErrorCode
from ..security.tokens import mint_upload_token, verify_upload_token
from .checks import UploadRejected, decode_upload
from .worker_client import Outcome
from .worker_client import extract as worker_extract

__all__ = ["UploadRejected", "UploadView", "handle_upload", "list_uploads", "request_transfer", "suggest_transfer"]

Extractor = Callable[[bytes, frozenset[str]], Outcome]


@dataclass(frozen=True)
class UploadView:
    upload_id: str
    filename: str
    status: str
    created_at: datetime
    extraction: dict[str, Any] | None
    code: str | None = None     # why it failed (fixed code), never content
    transfer: dict[str, Any] | None = None   # outcome of the transfer-credit rule, if a course was named
    suggestions: list[dict[str, Any]] | None = None   # closest NVTU courses, while no transfer is decided

    def to_json(self) -> dict[str, Any]:
        return {"upload_id": self.upload_id, "filename": self.filename, "status": self.status,
                "created_at": self.created_at.isoformat(), "extraction": self.extraction,
                "transfer": self.transfer, "suggestions": self.suggestions,
                **({"code": self.code} if self.code else {})}


KNOWN_CODES = {c.value for c in ErrorCode}


def parse_transfer_result(raw: str, course: str) -> dict[str, Any]:
    """'OK:CREDITED:<eq>:<focus>' | 'OK:PETITION:<id>:<eq>:<focus>' | 'E_*' from app_evaluate_transfer (010)
    -> a fixed shape. `equivalency` is coverage (share of the NVTU course's topics the syllabus covers); `focus`
    is the share of the syllabus's topics that belong to the NVTU course. Automatic credit needs both >= 0.70."""
    parts = (raw or "").split(":")
    try:
        if parts[:2] == ["OK", "CREDITED"] and len(parts) == 4:
            return {"course_code": course, "outcome": "credited", "equivalency": float(parts[2]),
                    "focus": float(parts[3])}
        if parts[:2] == ["OK", "PETITION"] and len(parts) == 5:
            return {"course_code": course, "outcome": "petition", "petition_id": int(parts[2]),
                    "equivalency": float(parts[3]), "focus": float(parts[4])}
    except ValueError:
        pass
    code = raw if raw in KNOWN_CODES else ErrorCode.E_INTERNAL.value
    return {"course_code": course, "outcome": "error", "code": code}


def evaluate_transfer(student_id: str, syllabus_id: str, course: str, *, connect=db.connect,
                      audit: Callable[[AuditEvent], None] = audit_record) -> dict[str, Any]:
    with connect("ingest_writer", student_id=student_id) as conn:
        (raw,) = conn.execute("SELECT app_evaluate_transfer(%s, %s)", (int(syllabus_id), course)).fetchone()
    result = parse_transfer_result(raw, course)
    verdict = {"credited": "OK:CREDITED", "petition": "OK:PETITION"}.get(result["outcome"], result.get("code", "E_INTERNAL"))
    audit(AuditEvent(phase="policy", user_id=student_id, tool="evaluate_transfer",
                     arguments={"syllabus_id": int(syllabus_id), "course_code": course,
                                "equivalency": result.get("equivalency"), "focus": result.get("focus"),
                                "petition_id": result.get("petition_id")},
                     verdict=verdict))
    return result


def suggest_transfer(student_id: str, syllabus_id: str, *, connect=db.connect) -> list[dict[str, Any]]:
    """Up to 3 NVTU courses ranked by two-way topic match (SQL, read only, 010). Empty if nothing overlaps."""
    with connect("ingest_writer", student_id=student_id) as conn:
        rows = conn.execute("SELECT course_code, title, credits, equivalency::float, focus::float "
                            "FROM app_suggest_transfer(%s)", (int(syllabus_id),)).fetchall()
    return [{"course_code": c, "title": t, "credits": int(cr), "equivalency": float(eq), "focus": float(fo)}
            for c, t, cr, eq, fo in rows]


class TransferNotFound(Exception):
    pass


def request_transfer(student_id: str, upload_id: str, course: str, *, connect=db.connect,
                     audit: Callable[[AuditEvent], None] = audit_record) -> dict[str, Any]:
    """The student confirmed `course` for one of their parsed uploads. student_id MUST come from the token.
    RLS on ingest_writer limits the lookup to the caller's own uploads; app_evaluate_transfer checks again."""
    with connect("ingest_writer", student_id=student_id) as conn:
        row = conn.execute("SELECT s.syllabus_id::text FROM syllabi s JOIN uploads u USING (upload_id) "
                           " WHERE u.upload_id = %s::uuid", (upload_id,)).fetchone()
    if row is None:
        raise TransferNotFound(upload_id)
    return evaluate_transfer(student_id, row[0], course, connect=connect, audit=audit)


def _index(syllabus_id: str) -> None:
    from ..indexer.runtime import index_new_syllabus   # lazy: loading the model is heavy
    index_new_syllabus(syllabus_id)


def handle_upload(student_id: str, filename: str, content_b64: str, *,
                  extractor: Extractor = worker_extract, connect=db.connect,
                  on_parsed: Callable[[str], None] = _index, target_course: str | None = None,
                  audit: Callable[[AuditEvent], None] = audit_record) -> UploadView:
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
        transfer = (evaluate_transfer(owner, syllabus_id, target_course, connect=connect, audit=audit)
                    if target_course else None)
        suggestions = None if transfer else suggest_transfer(owner, syllabus_id, connect=connect)
        return UploadView(upload_id, name, "parsed", created_at, e.model_dump(), transfer=transfer,
                          suggestions=suggestions)

    with connect("ingest_writer", student_id=student_id) as conn:
        conn.execute("UPDATE uploads SET status = 'failed' WHERE upload_id = %s", (upload_id,))
    return UploadView(upload_id, name, "failed", created_at, None, outcome.code)


def list_uploads(student_id: str, *, connect=db.connect) -> list[UploadView]:
    with connect("ingest_writer", student_id=student_id) as conn:
        rows = conn.execute(
            "SELECT u.upload_id::text, u.filename, u.status, u.created_at, s.course_code, "
            "       s.credit_hours::float, s.topics_covered, s.match_confidence::float, s.syllabus_id "
            "  FROM uploads u LEFT JOIN syllabi s USING (upload_id) "
            " ORDER BY u.created_at DESC LIMIT 50").fetchall()
    # Transfer outcomes per syllabus, read through the student's own RLS view of D4/D6.
    outcomes: dict[int, dict[str, Any]] = {}
    with connect("dispatch_rw", student_id=student_id) as conn:
        for sid, course, eq in conn.execute(
                "SELECT syllabus_id, course_code, equivalency::float FROM transfer_credits").fetchall():
            outcomes[int(sid)] = {"course_code": course, "outcome": "credited", "equivalency": eq}
        for sid, pid, course, status in conn.execute(
                "SELECT syllabus_id, petition_id, course_code, status FROM petitions "
                " WHERE kind = 'transfer_credit' ORDER BY petition_id").fetchall():
            if int(sid) not in outcomes or outcomes[int(sid)]["outcome"] != "credited":
                outcomes[int(sid)] = {"course_code": course, "outcome": "petition", "petition_id": int(pid),
                                      "petition_status": status}
    views = []
    for uid, fname, status, created, code, hours, topics, conf, syl in rows:
        transfer = None if syl is None else outcomes.get(int(syl))
        # Still undecided: offer the closest courses again, so a transfer can be requested from history later.
        suggestions = suggest_transfer(student_id, str(syl), connect=connect) if syl is not None and transfer is None else None
        views.append(UploadView(uid, fname, status, created,
                                None if code is None else {"course_code": code, "credit_hours": hours,
                                                           "topics_covered": topics, "match_confidence": conf},
                                transfer=transfer, suggestions=suggestions))
    return views
