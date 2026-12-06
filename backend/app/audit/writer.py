"""INSERT-only audit writer for D5 (contract 4; C-05 for T-09, T-15, T-18, T-21). Owner: Mostafa.

Writes as `audit_append` (INSERT only; the DB trigger computes ts, prev_hash and hash, DV-04).
Two rows per tool call: 'proposal' (with the guard's verdict) before anything runs, 'result' after.

Fail closed: if the proposal row cannot be written, the caller must not run the tool (a side
effect with no audit trail is exactly the repudiation gap T-09 describes). `record` raises
AuditUnavailable and never swallows the error.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable

from .. import db
from ..contracts.audit import AuditEvent
from .alerts import detector

log = logging.getLogger("uniguide.audit")

MAX_ARG_CHARS = 4000   # untrusted text in arguments is capped before it is stored


class AuditUnavailable(Exception):
    pass


def _cap(arguments: dict) -> dict:
    text = json.dumps(arguments, ensure_ascii=False, sort_keys=True, default=str)
    if len(text) <= MAX_ARG_CHARS:
        return json.loads(text)
    return {"_truncated": True, "_prefix": text[:MAX_ARG_CHARS]}


def record(event: AuditEvent, *, connect: Callable = db.connect) -> None:
    try:
        with connect("audit_append") as conn:
            conn.execute(
                "INSERT INTO audit_log (phase, user_id, agent_session, capability_id, tool, arguments, "
                "verdict, approver, prev_hash, hash) VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s, %s, '', '')",
                (event.phase, event.user_id, event.agent_session, event.capability_id, event.tool,
                 json.dumps(_cap(event.arguments), ensure_ascii=False, sort_keys=True), event.verdict,
                 event.approver))
    except Exception:
        log.exception("audit write failed (tool=%s phase=%s)", event.tool, event.phase)
        raise AuditUnavailable() from None
    detector.observe(event)
