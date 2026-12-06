"""Key material from the environment only (rule 1). Owner: Mikhael.

One master secret per purpose comes from the environment. Each token family then uses its own
derived key (HMAC-SHA256(master, label)), so a capability token can never verify as an upload
token or vice versa even though they share CAPABILITY_SIGNING_KEY. Placeholders and short keys are
refused: a missing or weak key fails closed instead of signing with something guessable.
"""

from __future__ import annotations

import hashlib
import hmac
import os

MIN_SECRET_LEN = 32
_PLACEHOLDERS = {"change-me", "changeme", "__RAND__", ""}


class SecretMissing(RuntimeError):
    """Raised when a required secret is missing or too weak. Never includes the value."""


def secret(name: str) -> bytes:
    value = os.environ.get(name, "")
    if value in _PLACEHOLDERS or len(value) < MIN_SECRET_LEN:
        raise SecretMissing(f"{name} is missing or shorter than {MIN_SECRET_LEN} characters")
    return value.encode("utf-8")


def derived(name: str, label: str) -> bytes:
    """Purpose-bound subkey: HMAC-SHA256(master, label)."""
    return hmac.new(secret(name), label.encode("utf-8"), hashlib.sha256).digest()
