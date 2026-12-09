"""Student petitions, advisor queue/decisions, admin CMS / kill switch / audit viewer. Called only by the BFF.

Student   GET  /v1/petitions                                   own petitions (RLS)
          GET  /v1/record                                      own standing, registered, completed, eligible courses (RLS)
Advisor   GET  /v1/advisor/petitions                           advisees' queue
          POST /v1/advisor/petitions/{id}/decision {decision, note?}   R10: the only approval path
Admin     GET/POST /v1/admin/catalog/requests                  C-15 (MFA-asserted admin JWT)
          POST /v1/admin/catalog/requests/{id}/{approve|reject}
          GET/POST /v1/admin/kill-switch {on}                  flow 19
          GET  /v1/admin/audit                                 D5, escaped in the UI

The BFF adds CSRF on every POST and only forwards these routes; the backend re-checks the role from
the JWT. There is deliberately no GET that changes anything.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Path
from pydantic import BaseModel, ConfigDict, StringConstraints

from .. import db
from ..advisor import service as advisor
from ..audit import alerts
from ..audit.verify import recent
from ..cms import service as cms
from ..contracts.errors import OK, ErrorCode
from ..dispatch import killswitch
from ..record import service as record
from .auth import Principal, require_admin, require_advisor, require_student
from .errors import ApiError

router = APIRouter()
Id = Annotated[int, Path(ge=1, le=9_999_999_999)]


# ------------------------------------------------------------------ student

@router.get("/v1/petitions")
def my_petitions(who: Principal = Depends(require_student)) -> dict[str, Any]:
    with db.connect("dispatch_rw", student_id=who.subject) as conn:
        rows = conn.execute("SELECT petition_id, course_code, kind, status, advisor_note FROM petitions "
                            "ORDER BY petition_id DESC LIMIT 50").fetchall()
    return {"items": [{"petition_id": int(p), "course_code": c, "kind": k, "status": s, "advisor_note": n}
                      for p, c, k, s, n in rows]}


@router.get("/v1/record")
def my_record(who: Principal = Depends(require_student)) -> dict[str, Any]:
    data = record.load_record(db.connect, who.subject)
    if not data:
        raise ApiError(404, ErrorCode.E_NOT_FOUND)
    return data


# ------------------------------------------------------------------ advisor (R10)

class DecisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    decision: Literal["approved", "rejected"]
    note: Annotated[str, StringConstraints(max_length=1000)] | None = None


@router.get("/v1/advisor/petitions")
def advisor_queue(who: Principal = Depends(require_advisor)) -> dict[str, Any]:
    return {"items": advisor.queue(who.subject)}


@router.post("/v1/advisor/petitions/{petition_id}/decision")
def advisor_decide(body: DecisionIn, petition_id: Id, who: Principal = Depends(require_advisor)) -> dict[str, Any]:
    code = advisor.decide(who.subject, petition_id, body.decision, body.note or None)
    if code != OK:
        raise ApiError(404 if code == ErrorCode.E_NOT_FOUND.value else 400, code)
    return {"petition_id": petition_id, "status": body.decision}


# ------------------------------------------------------------------ admin (C-15, C-05)

class CatalogRequestIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    catalog: dict[str, Any]


class EmptyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")


class KillIn(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    on: bool


def _cms(fn, *a, **k):
    try:
        return fn(*a, **k)
    except cms.CatalogError as exc:
        raise ApiError(exc.status, exc.code) from None


@router.get("/v1/admin/catalog/requests")
def catalog_requests(who: Principal = Depends(require_admin)) -> dict[str, Any]:
    return {"items": cms.list_requests()}


@router.post("/v1/admin/catalog/requests", status_code=201)
def catalog_propose(body: CatalogRequestIn, who: Principal = Depends(require_admin)) -> dict[str, Any]:
    return _cms(cms.propose, who.subject, body.catalog)


@router.post("/v1/admin/catalog/requests/{request_id}/{action}")
def catalog_decide(body: EmptyIn, request_id: Id, action: Literal["approve", "reject"],
                   who: Principal = Depends(require_admin)) -> dict[str, Any]:
    return _cms(cms.decide, who.subject, request_id, action)


def _ks_view(s: dict) -> dict:
    return {"on": s["on"], "updated_by": s["changed_by"], "updated_at": s["changed_at"]}


@router.get("/v1/admin/kill-switch")
def kill_get(who: Principal = Depends(require_admin)) -> dict[str, Any]:
    return _ks_view(killswitch.state())


@router.post("/v1/admin/kill-switch")
def kill_set(body: KillIn, who: Principal = Depends(require_admin)) -> dict[str, Any]:
    return _ks_view(killswitch.set_state(body.on, admin_id=who.subject))


@router.get("/v1/admin/audit")
def audit_view(who: Principal = Depends(require_admin)) -> dict[str, Any]:
    items = [{"id": r["id"], "ts": r["ts"], "actor": r["user_id"], "tool": r["tool"], "verdict": r["phase"],
              "code": r["verdict"], "args": r["arguments"], "hash": r["hash"]} for r in recent(200)]
    return {"items": items, "alerts": [a.__dict__ for a in list(alerts.detector.recent)[-20:]]}
