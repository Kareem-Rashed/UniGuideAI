"""Capability tokens and the OBO upload token (contract 3; C-10 for T-01/T-04/T-15, C-04). Owner: Mikhael.

Capability token: minted by 4.3 Policy guard for exactly one approved call, verified by 5 Tool
dispatch before it runs anything. It binds:
    sub  = the student the turn acts for (from the verified JWT, never from the model)
    act  = svc-uniguide-agent (the agent identity, distinct from user and system identities, R6)
    tool = the one tool, args_sha256 = hash of the validated arguments
    aud  = tool-dispatch, exp = iat + 60, jti = single use, session = agent session (for audit)
A token for register_section(CSCE-3401-01) is useless for any other tool, argument, student, or
second call. HS256 with a key derived for this purpose only; the algorithm is pinned on decode.

OBO upload token: issued when an upload is accepted, bound to (student, sha256 of the bytes),
5 minutes, single use, audience ingest-d1. The D1 write takes the owner from this token, so the
syllabus row is owned by whoever uploaded those exact bytes (flows 02/03).
"""

from __future__ import annotations

import time
import uuid
from typing import Any

import jwt
from pydantic import BaseModel, ValidationError

from ..contracts.capability import (AGENT_IDENTITY, CAPABILITY_TTL_SECONDS, DISPATCH_AUDIENCE,
                                    CapabilityClaims, args_sha256)
from ..contracts.tools import TOOLS
from .keys import derived
from .replay import ReplayStore

ALG = "HS256"
KEY_ENV = "CAPABILITY_SIGNING_KEY"
OBO_AUDIENCE = "ingest-d1"
OBO_TTL_SECONDS = 5 * 60


class TokenRejected(Exception):
    """Signature, audience, expiry, replay, binding or shape failure. Maps to E_TOKEN."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason     # for the server log / audit verdict only, never for the client


_capability_replay = ReplayStore()
_obo_replay = ReplayStore()


def _cap_key() -> bytes:
    return derived(KEY_ENV, "capability/v1")


def _obo_key() -> bytes:
    return derived(KEY_ENV, "obo-upload/v1")


# ------------------------------------------------------------------ capability tokens

def mint_capability(*, student_id: str, tool: str, args: BaseModel | dict[str, Any], session: str,
                    now: int | None = None) -> tuple[str, CapabilityClaims]:
    if tool not in TOOLS:
        raise ValueError("unknown tool")
    t = int(time.time()) if now is None else now
    claims = CapabilityClaims(
        sub=student_id, act=AGENT_IDENTITY, tool=tool, args_sha256=args_sha256(args),
        aud=DISPATCH_AUDIENCE, iat=t, exp=t + CAPABILITY_TTL_SECONDS, jti=str(uuid.uuid4()),
        session=session)
    token = jwt.encode(claims.model_dump(), _cap_key(), algorithm=ALG, headers={"typ": "cap+jwt"})
    return token, claims


def verify_capability(token: str, *, tool: str, args: BaseModel | dict[str, Any],
                      now: int | None = None, replay: ReplayStore | None = None) -> CapabilityClaims:
    """Everything dispatch must check before running a tool. Consumes the jti on success."""
    store = _capability_replay if replay is None else replay
    t = int(time.time()) if now is None else now
    try:
        header = jwt.get_unverified_header(token)
        if header.get("typ") != "cap+jwt":
            raise TokenRejected("typ")
        raw = jwt.decode(token, _cap_key(), algorithms=[ALG], audience=DISPATCH_AUDIENCE,
                         options={"require": ["exp", "iat", "jti", "sub", "aud"], "verify_exp": False})
    except TokenRejected:
        raise
    except jwt.PyJWTError:
        raise TokenRejected("signature") from None
    try:
        claims = CapabilityClaims.model_validate(raw)
    except ValidationError:
        raise TokenRejected("claims") from None
    if claims.exp <= t:
        raise TokenRejected("expired")
    if claims.exp - claims.iat > CAPABILITY_TTL_SECONDS or claims.iat > t + 5:
        raise TokenRejected("lifetime")
    if claims.tool != tool:
        raise TokenRejected("tool")
    if claims.args_sha256 != args_sha256(args):
        raise TokenRejected("args")
    if not store.consume(claims.jti, claims.exp, now=t):
        raise TokenRejected("replay")
    return claims


# ------------------------------------------------------------------ OBO upload token

def mint_upload_token(*, student_id: str, content_sha256: str, now: int | None = None) -> str:
    t = int(time.time()) if now is None else now
    claims = {"sub": student_id, "aud": OBO_AUDIENCE, "upload_sha256": content_sha256,
              "iat": t, "exp": t + OBO_TTL_SECONDS, "jti": str(uuid.uuid4())}
    return jwt.encode(claims, _obo_key(), algorithm=ALG, headers={"typ": "obo+jwt"})


def verify_upload_token(token: str, *, content_sha256: str, now: int | None = None,
                        replay: ReplayStore | None = None) -> str:
    """Returns the owning student_id. Consumes the jti on success."""
    store = _obo_replay if replay is None else replay
    t = int(time.time()) if now is None else now
    try:
        if jwt.get_unverified_header(token).get("typ") != "obo+jwt":
            raise TokenRejected("typ")
        c = jwt.decode(token, _obo_key(), algorithms=[ALG], audience=OBO_AUDIENCE,
                       options={"require": ["exp", "iat", "jti", "sub", "aud"], "verify_exp": False})
    except TokenRejected:
        raise
    except jwt.PyJWTError:
        raise TokenRejected("signature") from None
    if int(c["exp"]) <= t or int(c["exp"]) - int(c["iat"]) > OBO_TTL_SECONDS:
        raise TokenRejected("expired")
    if c.get("upload_sha256") != content_sha256:
        raise TokenRejected("binding")
    sub = c.get("sub")
    if not isinstance(sub, str) or not sub.isdigit() or len(sub) != 7:
        raise TokenRejected("claims")
    if not store.consume(str(c["jti"]), int(c["exp"]), now=t):
        raise TokenRejected("replay")
    return sub
