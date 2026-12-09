"""Audit event schema (contract 4, owner: Mostafa). Frozen at end of Phase 0.

Two rows per tool call: phase='proposal' (with the guard's verdict) then phase='result'.
Human actions (advisor decisions) use phase='human'; admin actions (catalog, kill switch) 'admin';
rule decisions with no human and no model (the 70% transfer-credit rule) 'policy'.
prev_hash, hash and ts are set by the database trigger (DV-04); writers never supply them.
`arguments` may hold untrusted content: viewers must display it as escaped text only (invariant 9).
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class AuditEvent(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    phase: Literal["proposal", "result", "human", "admin", "policy"]
    user_id: str
    agent_session: UUID | None = None
    capability_id: str | None = None   # the capability token's jti
    tool: str
    arguments: dict[str, Any] = {}
    verdict: str                       # 'allowed' / 'denied:<E_*>' / 'OK' / an E_* code
    approver: str | None = None


def canonical_payload(*, id: int, ts: datetime, phase: str, user_id: str, agent_session: UUID | None,
                      capability_id: str | None, tool: str, arguments_text: str, verdict: str,
                      approver: str | None, prev_hash: str) -> str:
    """Mirror of app.audit_payload() in SQL. `arguments_text` must be Postgres's own jsonb::text
    rendering (select it as text), so the verifier does not re-serialize JSON differently."""
    ts_utc = ts.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    return "|".join([str(id), ts_utc, phase, user_id, str(agent_session) if agent_session else "",
                     capability_id or "", tool, arguments_text, verdict, approver or "", prev_hash])


def row_hash(**fields: Any) -> str:
    return hashlib.sha256(canonical_payload(**fields).encode("utf-8")).hexdigest()


GENESIS_HASH = "0" * 64
