"""Dev SSO issuer and JWT verification (IMPLEMENTATION.md §6.7; C-04 for T-02, C-15 for T-21). Owner: Mikhael.

Stands in for the university SSO. The issuer and the verifier are separate objects: the verifier
only ever holds the public key, so code that verifies tokens cannot mint them.

- RS256 only; `alg` from the token header is never trusted (algorithms pinned on decode).
- 30-minute lifetime; iss, aud, sub, role, sid, iat, exp, jti all required.
- `sub` must have the shape of its role's ID (7-digit student, ADVnnn, ADMnnn).
- Admin tokens carry amr=["pwd","mfa"]. The MFA step itself is a stub in dev (documented in the
  system card); admin routes still refuse any token without "mfa" in amr.
- The issuer refuses to run when UNIGUIDE_ENV=prod: there, tokens come from the real IdP and only
  its public key is configured (SSO_PUBLIC_KEY_PEM).

Key: SSO_PRIVATE_KEY_PEM if set, else an RSA-2048 key generated in memory at start-up (dev only;
a restart signs everyone out, which is acceptable for a dev issuer).
"""

from __future__ import annotations

import os
import re
import threading
import time
import uuid
from dataclasses import dataclass
from typing import Literal

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

ISSUER = "nvtu-dev-sso"
AUDIENCE = "uniguide-backend"
LIFETIME_SECONDS = 30 * 60
ALGORITHM = "RS256"

Role = Literal["student", "advisor", "admin"]
SUBJECT_RE: dict[str, re.Pattern[str]] = {
    "student": re.compile(r"^[0-9]{7}$"),
    "advisor": re.compile(r"^ADV[0-9]{3}$"),
    "admin": re.compile(r"^ADM[0-9]{3}$"),
}


@dataclass(frozen=True)
class DirectoryEntry:
    subject: str
    role: Role
    display: str


# Synthetic directory (brief §3.1). Student and advisor IDs exist in db/seed/out/seed.sql:
# Malek 2026014 is the M1 §1.6 walk-through student, Nour 2026002 the second student, ADV001 is
# both students' advisor. Admins have no DB row; they only act through the CMS endpoints.
DIRECTORY: dict[str, DirectoryEntry] = {
    "malek": DirectoryEntry("2026014", "student", "Malek Fawzy (2026014)"),
    "nour": DirectoryEntry("2026002", "student", "Nour Adel (2026002)"),
    "advisor1": DirectoryEntry("ADV001", "advisor", "Dr. Hoda Saleh (ADV001)"),
    "admin1": DirectoryEntry("ADM001", "admin", "Admin 1 (ADM001)"),
    "admin2": DirectoryEntry("ADM002", "admin", "Admin 2 (ADM002)"),
}


class InvalidToken(Exception):
    """Any verification failure. Deliberately carries no detail for the client."""


@dataclass(frozen=True)
class Identity:
    subject: str
    role: Role
    session: str          # sid: one login session, used as the agent session in audit rows
    amr: tuple[str, ...]


class Verifier:
    def __init__(self, public_key) -> None:
        self._key = public_key

    def verify(self, token: str, *, now: float | None = None) -> Identity:
        try:
            claims = jwt.decode(
                token, self._key, algorithms=[ALGORITHM], audience=AUDIENCE, issuer=ISSUER,
                options={"require": ["exp", "iat", "sub", "aud", "iss", "jti", "role", "sid"]},
                leeway=0,
            )
        except jwt.PyJWTError:
            raise InvalidToken() from None
        role, sub, sid = claims.get("role"), claims.get("sub"), claims.get("sid")
        if role not in SUBJECT_RE or not isinstance(sub, str) or not SUBJECT_RE[role].fullmatch(sub):
            raise InvalidToken()
        if not isinstance(sid, str):
            raise InvalidToken()
        try:
            uuid.UUID(sid)
        except ValueError:
            raise InvalidToken() from None
        if int(claims["exp"]) - int(claims["iat"]) > LIFETIME_SECONDS:
            raise InvalidToken()          # a token valid longer than policy was not minted by us
        amr = claims.get("amr", [])
        if not isinstance(amr, list) or not all(isinstance(a, str) for a in amr):
            raise InvalidToken()
        return Identity(sub, role, sid, tuple(amr))


class DevIssuer:
    def __init__(self, private_key) -> None:
        self._key = private_key

    def issue(self, username: str, *, now: int | None = None) -> tuple[str, DirectoryEntry]:
        entry = DIRECTORY.get(username)
        if entry is None:
            raise LookupError("unknown user")
        t = int(time.time()) if now is None else now
        claims = {
            "iss": ISSUER, "aud": AUDIENCE, "sub": entry.subject, "role": entry.role,
            "sid": str(uuid.uuid4()), "jti": str(uuid.uuid4()),
            "iat": t, "exp": t + LIFETIME_SECONDS,
            "amr": ["pwd", "mfa"] if entry.role == "admin" else ["pwd"],
        }
        return jwt.encode(claims, self._key, algorithm=ALGORITHM), entry


# ------------------------------------------------------------------ process-wide instances

_lock = threading.Lock()
_issuer: DevIssuer | None = None
_verifier: Verifier | None = None


def _is_prod() -> bool:
    return os.environ.get("UNIGUIDE_ENV", "dev") == "prod"


def _load() -> None:
    global _issuer, _verifier
    pem = os.environ.get("SSO_PRIVATE_KEY_PEM")
    if _is_prod():
        pub_pem = os.environ.get("SSO_PUBLIC_KEY_PEM")
        if not pub_pem:
            raise RuntimeError("SSO_PUBLIC_KEY_PEM is required in prod")
        _verifier = Verifier(serialization.load_pem_public_key(pub_pem.encode()))
        _issuer = None
        return
    if pem:
        private = serialization.load_pem_private_key(pem.encode(), password=None)
    else:
        private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    _issuer = DevIssuer(private)
    _verifier = Verifier(private.public_key())


def verifier() -> Verifier:
    with _lock:
        if _verifier is None:
            _load()
        assert _verifier is not None
        return _verifier


def dev_issuer() -> DevIssuer:
    if _is_prod():
        raise RuntimeError("the dev SSO issuer is disabled in prod")
    with _lock:
        if _issuer is None:
            _load()
        assert _issuer is not None
        return _issuer


def reset_for_tests() -> None:
    global _issuer, _verifier
    with _lock:
        _issuer = _verifier = None
