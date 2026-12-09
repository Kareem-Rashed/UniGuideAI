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

import hashlib
import hmac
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
    password_hash: str = ""     # "scrypt$n$r$p$salt_hex$hash_hex"; never a plaintext password


# Synthetic directory (brief §3.1). Student and advisor IDs exist in db/seed/out/seed.sql:
# Malek 2026014 is the M1 §1.6 walk-through student, Nour 2026002 the second student, ADV001 is
# both students' advisor. Admins have no DB row; they only act through the CMS endpoints.
DIRECTORY: dict[str, DirectoryEntry] = {
    "malek": DirectoryEntry("2026014", "student", "Malek Fawzy (2026014)",
        "scrypt$16384$8$1$068197a81b8dfbe969738f878bbe2180$bbaee4e9c85ad1a12ea7f808028f33ce921bc58f9c6721ba022b5821f9ad03fb"),
    "nour": DirectoryEntry("2026002", "student", "Nour Adel (2026002)",
        "scrypt$16384$8$1$23001c6746de9eed917886921f26e57e$6c4a0f49daf5c266086ec043c1312e39b4b70751312e1e159ab5a5d0ce17b0a8"),
    "advisor1": DirectoryEntry("ADV001", "advisor", "Dr. Hoda Saleh (ADV001)",
        "scrypt$16384$8$1$9f39304421deab4ae6126a627078a615$446bbb1ce023c812a475ea6919d04f4e334d62334e4a22cb1b8586f75d6fb933"),
    "admin1": DirectoryEntry("ADM001", "admin", "Admin 1 (ADM001)",
        "scrypt$16384$8$1$f513c15eef66ed9dbe166ff0b5faad4e$885d1ae4d47dc84275c5a27ea5d8d252bf09bf4624a4e94419121f623a81ac5a"),
    "admin2": DirectoryEntry("ADM002", "admin", "Admin 2 (ADM002)",
        "scrypt$16384$8$1$9c142087069bbbe1bff341b94330f4cc$b5d10456f15736af46e4f660b56b4e3e634025634324c2b11bc7ac041459f42a"),
}

# Verified against when the username is unknown, so a wrong user and a wrong password cost the same time.
_DUMMY_HASH = ("scrypt$16384$8$1$f75ecaf29ee3b5b71c901a95d0d9bb88$"
               "d7dd95231cc4c3b3102094d3ad088cf3a436d8f170dcf84a0f7dfb7a22b94aa1")


def hash_password(password: str, *, salt: bytes | None = None) -> str:
    salt = os.urandom(16) if salt is None else salt
    h = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return f"scrypt$16384$8$1${salt.hex()}${h.hex()}"


def check_password(password: str, stored: str) -> bool:
    try:
        scheme, n, r, p, salt, digest = stored.split("$")
        if scheme != "scrypt":
            return False
        got = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p), dklen=32)
        return hmac.compare_digest(got, bytes.fromhex(digest))
    except ValueError:
        return False


class LoginLocked(Exception):
    """Too many failed sign-ins for this username inside the window."""


MAX_FAILURES = 5
LOCK_WINDOW_SECONDS = 5 * 60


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
        self._failures: dict[str, list[float]] = {}
        self._flock = threading.Lock()

    def authenticate(self, username: str, password: str, *, now: float | None = None) -> tuple[str, DirectoryEntry]:
        """Check the password, then issue a token. LookupError for any wrong user or password (same time, same
        answer); LoginLocked after MAX_FAILURES wrong attempts for one username inside LOCK_WINDOW_SECONDS.
        In-process counter: fine for the single-replica deployment (DV-10(c))."""
        t = time.time() if now is None else now
        with self._flock:
            recent = [f for f in self._failures.get(username, []) if t - f < LOCK_WINDOW_SECONDS]
            self._failures[username] = recent
            if len(recent) >= MAX_FAILURES:
                raise LoginLocked()
        entry = DIRECTORY.get(username)
        ok = check_password(password, entry.password_hash if entry and entry.password_hash else _DUMMY_HASH)
        if entry is None or not entry.password_hash or not ok:
            with self._flock:
                self._failures.setdefault(username, []).append(t)
            raise LookupError("unknown user or wrong password")
        with self._flock:
            self._failures.pop(username, None)
        return self.issue(username)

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
