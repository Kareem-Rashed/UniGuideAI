"""HMAC capability for mail-mcp calls (contract 3; C-13 for T-10, T-15). Owner: Mikhael.

Tool dispatch attaches one to every send_templated_email call (flow 15). mail-mcp verifies it with
its own copy of MCP_HMAC_KEY (mail_mcp/capability.py, same wire format, cross-checked by a shared
test vector) and then reads the recipient for `sub` from D4 itself. The capability binds one
template and one reference for one student, for 60 seconds, once.

Wire format:  base64url(canonical JSON claims) "." hex(HMAC-SHA256(key, base64url part))
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import time
import uuid

from ..contracts.capability import MCP_AUDIENCE, McpCapability, canonical_json
from ..contracts.tools import TemplateId
from .keys import secret

KEY_ENV = "MCP_HMAC_KEY"
TTL_SECONDS = 60


def encode(claims: McpCapability, key: bytes) -> str:
    body = base64.urlsafe_b64encode(canonical_json(claims.model_dump(mode="json"))).rstrip(b"=")
    mac = hmac.new(key, body, hashlib.sha256).hexdigest()
    return f"{body.decode('ascii')}.{mac}"


def mint(*, template_id: TemplateId, reference_id: str, student_id: str,
         now: int | None = None) -> tuple[str, McpCapability]:
    t = int(time.time()) if now is None else now
    claims = McpCapability(template_id=template_id, reference_id=reference_id, sub=student_id,
                           aud=MCP_AUDIENCE, exp=t + TTL_SECONDS, jti=str(uuid.uuid4()))
    return encode(claims, secret(KEY_ENV)), claims
