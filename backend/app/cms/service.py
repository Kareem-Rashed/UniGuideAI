"""2 CMS: catalog change requests with two-admin approval (C-15 for T-21; flow 05 -> 06 -> D2). Owners: Kareem + Mikhael.

- An admin uploads a catalog JSON; it is schema-checked (strict, bounded) and stored as a pending
  request. Nothing touches D2 yet.
- A DIFFERENT admin approves it: the diff is applied (insert/update only, never delete) as
  `catalog_admin` in the same transaction that marks it applied. The table's CHECK
  (approved_by <> proposed_by) enforces the second-admin rule in SQL as well as here.
- Admin routes require an MFA-asserted admin JWT (api.auth.require_admin).
- Every request, approval and rejection writes an 'admin' audit row first.
- After an approval the catalog is re-embedded (best effort; `make index` rebuilds).
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from .. import db
from ..audit.writer import record
from ..contracts.audit import AuditEvent
from ..contracts.errors import ErrorCode
from ..contracts.tools import COURSE_CODE_RE, SECTION_ID_RE

log = logging.getLogger("uniguide.cms")


class _S(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class CourseIn(_S):
    course_code: Annotated[str, StringConstraints(pattern=COURSE_CODE_RE)]
    title: Annotated[str, StringConstraints(min_length=1, max_length=200)]
    credits: Annotated[int, Field(ge=0, le=6)]
    description: Annotated[str, StringConstraints(max_length=4000)] = ""
    prerequisites: Annotated[list[Annotated[str, StringConstraints(pattern=COURSE_CODE_RE)]], Field(max_length=10)] = []


class SectionIn(_S):
    section_id: Annotated[str, StringConstraints(pattern=SECTION_ID_RE)]
    course_code: Annotated[str, StringConstraints(pattern=COURSE_CODE_RE)]
    schedule: Annotated[str, StringConstraints(max_length=100)] = ""
    capacity: Annotated[int, Field(ge=1, le=500)]


class CatalogIn(_S):
    courses: Annotated[list[CourseIn], Field(max_length=500)]
    sections: Annotated[list[SectionIn], Field(max_length=2000)]


class CatalogError(Exception):
    def __init__(self, code: ErrorCode, status: int = 400) -> None:
        super().__init__(code.value)
        self.code, self.status = code, status


def _view(r) -> dict:
    rid, proposed, approved, status, diff, created = r
    d = diff if isinstance(diff, dict) else json.loads(diff)
    return {"request_id": int(rid), "requested_by": proposed, "approved_by": approved, "status": status,
            "courses": len(d.get("courses", [])), "sections": len(d.get("sections", [])),
            "created_at": created.isoformat()}


SELECT = "SELECT id, proposed_by, approved_by, status, diff, created_at FROM catalog_change_requests"


def list_requests(*, connect: Callable = db.connect) -> list[dict]:
    with connect("catalog_admin") as conn:
        return [_view(r) for r in conn.execute(SELECT + " ORDER BY id DESC LIMIT 100").fetchall()]


def validate(catalog: dict) -> CatalogIn:
    try:
        cat = CatalogIn.model_validate_json(json.dumps(catalog))
    except Exception:
        raise CatalogError(ErrorCode.E_INVALID) from None
    codes = {c.course_code for c in cat.courses}
    for s in cat.sections:
        if not s.section_id.startswith(s.course_code + "-"):
            raise CatalogError(ErrorCode.E_INVALID)
    for c in cat.courses:
        if c.course_code in c.prerequisites:
            raise CatalogError(ErrorCode.E_INVALID)
    if len(codes) != len(cat.courses):
        raise CatalogError(ErrorCode.E_INVALID)
    return cat


def propose(admin_id: str, catalog: dict, *, connect: Callable = db.connect,
            audit: Callable[[AuditEvent], None] = record) -> dict:
    cat = validate(catalog)
    diff = cat.model_dump()
    audit(AuditEvent(phase="admin", user_id=admin_id, tool="catalog_change_request",
                     arguments={"courses": len(cat.courses), "sections": len(cat.sections)}, verdict="pending"))
    with connect("catalog_admin") as conn:
        row = conn.execute("INSERT INTO catalog_change_requests (proposed_by, diff) VALUES (%s, %s::jsonb) "
                           "RETURNING id, proposed_by, approved_by, status, diff, created_at",
                           (admin_id, json.dumps(diff))).fetchone()
    return _view(row)


def decide(admin_id: str, request_id: int, action: str, *, connect: Callable = db.connect,
           audit: Callable[[AuditEvent], None] = record, reindex: Callable[[], None] | None = None) -> dict:
    if action not in ("approve", "reject"):
        raise CatalogError(ErrorCode.E_INVALID)
    with connect("catalog_admin") as conn:
        row = conn.execute(SELECT + " WHERE id = %s FOR UPDATE", (request_id,)).fetchone()
        if row is None:
            raise CatalogError(ErrorCode.E_NOT_FOUND, 404)
        if row[3] != "pending":
            raise CatalogError(ErrorCode.E_INVALID, 409)
        if row[1] == admin_id:
            audit(AuditEvent(phase="admin", user_id=admin_id, tool=f"catalog_{action}",
                             arguments={"request_id": request_id}, verdict="denied:E_DENIED"))
            raise CatalogError(ErrorCode.E_DENIED, 403)        # C-15: a second admin must decide
        audit(AuditEvent(phase="admin", user_id=admin_id, tool=f"catalog_{action}",
                         arguments={"request_id": request_id}, verdict="applied" if action == "approve" else "rejected",
                         approver=admin_id))
        if action == "reject":
            conn.execute("UPDATE catalog_change_requests SET status = 'rejected', approved_by = %s, decided_at = now() "
                         "WHERE id = %s", (admin_id, request_id))
        else:
            cat = CatalogIn.model_validate_json(json.dumps(row[4] if isinstance(row[4], dict) else json.loads(row[4])))
            _apply(conn, cat)
            conn.execute("UPDATE catalog_change_requests SET status = 'applied', approved_by = %s, decided_at = now() "
                         "WHERE id = %s", (admin_id, request_id))
        out = conn.execute(SELECT + " WHERE id = %s", (request_id,)).fetchone()
    if action == "approve":
        try:
            (reindex or _reindex_catalog)()
        except Exception:
            log.exception("catalog reindex failed; run `make index`")
    return _view(out)


def _apply(conn, cat: CatalogIn) -> None:
    for c in cat.courses:
        conn.execute("INSERT INTO courses (course_code, title, credits, description) VALUES (%s, %s, %s, %s) "
                     "ON CONFLICT (course_code) DO UPDATE SET title = EXCLUDED.title, credits = EXCLUDED.credits, "
                     "description = EXCLUDED.description", (c.course_code, c.title, c.credits, c.description))
    for c in cat.courses:
        conn.execute("DELETE FROM prerequisites WHERE course_code = %s", (c.course_code,))
        for p in c.prerequisites:
            conn.execute("INSERT INTO prerequisites (course_code, prereq_code) VALUES (%s, %s)", (c.course_code, p))
    for s in cat.sections:
        conn.execute("INSERT INTO sections (section_id, course_code, schedule, capacity) VALUES (%s, %s, %s, %s) "
                     "ON CONFLICT (section_id) DO UPDATE SET schedule = EXCLUDED.schedule, capacity = EXCLUDED.capacity",
                     (s.section_id, s.course_code, s.schedule, s.capacity))


def _reindex_catalog() -> None:
    from ..indexer.indexer import reindex_catalog
    from ..indexer.runtime import get_embedder
    reindex_catalog(get_embedder())
