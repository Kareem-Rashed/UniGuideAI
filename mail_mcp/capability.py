"""Verifier for the HMAC capability Tool dispatch attaches to each call (C-13, T-10, T-15).

Wire format (minted by backend/app/security/mcp_cap.py, cross-checked by a shared test vector):
    base64url_nopad(canonical_json(claims)) "." hex(HMAC-SHA256(MCP_HMAC_KEY bytes, base64url part bytes))
Claims: template_id, reference_id, sub (7 digits), aud == "mail-mcp", exp (unix int), jti (uuid string).
Every failure raises CapabilityError; the reason is for the server log only, never for the caller.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import os
import re
import threading
import time

AUDIENCE = "mail-mcp"
TTL_SECONDS = 60
SKEW_SECONDS = 5
MAX_CAP_LEN = 2048
MIN_SECRET_LEN = 32
_PLACEHOLDERS = {"change-me", "changeme", "__RAND__", ""}
_KEYS = {"template_id", "reference_id", "sub", "aud", "exp", "jti"}
_REF_RE = re.compile(r"^([A-Z]{4}-[0-9]{4}-[0-9]{2}|P[0-9]{1,10})$")
_SUB_RE = re.compile(r"^[0-9]{7}$")
_JTI_RE = re.compile(r"^[0-9a-f-]{36}$")
_TEMPLATE_RE = re.compile(r"^[a-z_]{1,64}$")
_B64_RE = re.compile(r"^[A-Za-z0-9_-]+$")
_MAC_RE = re.compile(r"^[0-9a-f]{64}$")


class CapabilityError(Exception):
    """Capability rejected. `reason` is a short internal code; do not return it to the caller."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class SecretMissing(RuntimeError):
    """A required secret is missing or weak. Never includes the value."""


def secret(name: str, env: "dict[str, str] | None" = None) -> bytes:
    """Mirror of backend/app/security/keys.py: fail closed on missing, placeholder or short keys."""
    value = (os.environ if env is None else env).get(name, "")
    if value in _PLACEHOLDERS or len(value) < MIN_SECRET_LEN:
        raise SecretMissing(f"{name} is missing or shorter than {MIN_SECRET_LEN} characters")
    return value.encode("utf-8")


def canonical_json(obj: object) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def encode(claims: dict, key: bytes) -> str:
    """Mint a capability (tests and the shared vector only; the backend is the real minter)."""
    body = base64.urlsafe_b64encode(canonical_json(claims)).rstrip(b"=")
    return f"{body.decode('ascii')}.{hmac.new(key, body, hashlib.sha256).hexdigest()}"


class ReplayStore:
    """Single-use jti store, in-process and bounded. Fails closed when full of live entries."""

    def __init__(self, max_entries: int = 100_000) -> None:
        self._seen: dict[str, int] = {}
        self._lock = threading.Lock()
        self._max = max_entries

    def consume(self, jti: str, exp: int, *, now: int | None = None) -> bool:
        t = int(time.time()) if now is None else now
        with self._lock:
            if jti in self._seen:
                return False
            if len(self._seen) >= self._max:
                self._seen = {k: v for k, v in self._seen.items() if v >= t}
                if len(self._seen) >= self._max:
                    return False
            self._seen[jti] = exp
            return True


def verify(cap: str, *, template_id: str, reference_id: str, key: bytes | None = None,
           replay: ReplayStore | None = None, now: int | None = None) -> str:
    """Return the verified `sub` or raise CapabilityError. Consumes the jti only on full success."""
    key = secret("MCP_HMAC_KEY") if key is None else key
    replay = _DEFAULT_REPLAY if replay is None else replay
    t = int(time.time()) if now is None else now

    if not isinstance(cap, str) or not cap or len(cap) > MAX_CAP_LEN or not cap.isascii():
        raise CapabilityError("format")
    parts = cap.split(".")
    if len(parts) != 2:
        raise CapabilityError("format")
    body, mac = parts
    if not _B64_RE.match(body) or not _MAC_RE.match(mac):
        raise CapabilityError("format")

    expected = hmac.new(key, body.encode("ascii"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected.encode("ascii"), mac.encode("ascii")):
        raise CapabilityError("hmac")

    try:
        claims = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    except (ValueError, binascii.Error):
        raise CapabilityError("claims_decode") from None
    if not isinstance(claims, dict) or set(claims) != _KEYS:
        raise CapabilityError("claims_shape")

    c_tpl, c_ref, sub, aud, exp, jti = (claims[k] for k in
                                        ("template_id", "reference_id", "sub", "aud", "exp", "jti"))
    if not (isinstance(c_tpl, str) and _TEMPLATE_RE.match(c_tpl)
            and isinstance(c_ref, str) and _REF_RE.match(c_ref)
            and isinstance(sub, str) and _SUB_RE.match(sub)
            and isinstance(jti, str) and _JTI_RE.match(jti)
            and type(exp) is int):
        raise CapabilityError("claims_values")
    if aud != AUDIENCE:
        raise CapabilityError("aud")
    if exp <= t:
        raise CapabilityError("expired")
    if exp - t > TTL_SECONDS + SKEW_SECONDS:
        raise CapabilityError("ttl")
    if c_tpl != template_id or c_ref != reference_id:
        raise CapabilityError("binding")
    if not replay.consume(jti, exp, now=t):
        raise CapabilityError("replay")
    return sub


_DEFAULT_REPLAY = ReplayStore()


def jti_of(cap: str) -> str:
    """Best-effort jti for logging after verification attempts; '-' if unreadable. No trust implied."""
    try:
        body = cap.split(".")[0]
        j = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4))).get("jti", "-")
        return j if isinstance(j, str) and _JTI_RE.match(j) else "-"
    except Exception:  # noqa: BLE001 - logging helper must never raise
        return "-"
