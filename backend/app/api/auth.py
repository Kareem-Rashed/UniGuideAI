"""Who is calling: the seam between the API routes and token verification (C-04, invariant 3).

Routes depend on `require_student` / `require_advisor` / `require_admin` and get a Principal whose
subject comes from a verified JWT (app.security.verify_request), never from the request body.
Fail closed: if verification is unavailable every request is refused. Tests replace these with
FastAPI dependency_overrides.

POST /v1/auth/dev-login {username} -> {access_token, role, user}
    Dev SSO stand-in (§6.7). Called only by the BFF; refused (404) when UNIGUIDE_ENV=prod.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Annotated, Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, StringConstraints

from ..contracts.errors import ErrorCode
from .errors import ApiError


@dataclass(frozen=True)
class Principal:
    subject: str                                   # student_id / advisor_id / admin_id from the verified token
    role: Literal["student", "advisor", "admin"]
    session: str | None = None                     # login session id (sid); the agent session in audit rows
    amr: tuple[str, ...] = field(default=())       # authentication methods; admins need "mfa" (C-15)


def _verified(request: Request) -> Principal:
    try:
        from ..security import verify_request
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


def require_admin(request: Request) -> Principal:
    p = _verified(request)
    if p.role != "admin" or "mfa" not in p.amr:
        raise ApiError(403, ErrorCode.E_DENIED)
    return p


# ------------------------------------------------------------------ dev SSO login

router = APIRouter()


class DevLoginIn(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    username: Annotated[str, StringConstraints(pattern=r"^[a-z0-9]{1,32}$")]


@router.post("/v1/auth/dev-login")
def dev_login(body: DevLoginIn) -> dict[str, str]:
    if os.environ.get("UNIGUIDE_ENV", "dev") == "prod":
        raise ApiError(404, ErrorCode.E_NOT_FOUND)
    from ..security.sso import dev_issuer
    try:
        token, entry = dev_issuer().issue(body.username)
    except LookupError:
        raise ApiError(401, ErrorCode.E_AUTH) from None
    return {"access_token": token, "role": entry.role, "user": entry.display}
