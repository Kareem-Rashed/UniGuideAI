"""Who is calling: the seam between the API routes and Mikhael's token verification (C-04, invariant 3).

Routes depend on `require_student` / `require_advisor` and get a Principal whose subject comes
from a verified JWT, never from the request body. Until backend/app/security/ provides
`verify_request(request) -> Principal` (plan.md Day 2, Mikhael), these refuse every request:
fail closed, no dev bypass. Tests replace them with FastAPI dependency_overrides.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from fastapi import Request

from ..contracts.errors import ErrorCode
from .errors import ApiError


@dataclass(frozen=True)
class Principal:
    subject: str                                   # student_id or advisor_id from the verified token
    role: Literal["student", "advisor", "admin"]


def _verified(request: Request) -> Principal:
    try:
        from ..security import verify_request      # type: ignore[attr-defined]
    except ImportError:
        raise ApiError(401, ErrorCode.E_AUTH) from None
    principal = verify_request(request)
    if not isinstance(principal, Principal):
        raise ApiError(401, ErrorCode.E_AUTH)
    return principal


def require_student(request: Request) -> Principal:
    p = _verified(request)
    if p.role != "student":
        raise ApiError(403, ErrorCode.E_DENIED)
    return p


def require_advisor(request: Request) -> Principal:
    p = _verified(request)
    if p.role != "advisor":
        raise ApiError(403, ErrorCode.E_DENIED)
    return p
