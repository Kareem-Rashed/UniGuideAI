"""Hash-chain verifier for D5 (C-05, T-09). Owner: Mostafa.

    docker compose exec backend python -m app.audit verify      # exit 0 = chain intact

Recomputes every row's hash from its fields (contracts/audit.py mirrors app.audit_payload() in SQL)
and checks each prev_hash links to the row before it. Reads as `audit_reader` (SELECT only).
`arguments::text` is selected as Postgres renders it, so JSON is never re-serialised differently.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from .. import db
from ..contracts.audit import GENESIS_HASH, row_hash


@dataclass(frozen=True)
class ChainRow:
    id: int
    ts: datetime
    phase: str
    user_id: str
    agent_session: UUID | None
    capability_id: str | None
    tool: str
    arguments_text: str
    verdict: str
    approver: str | None
    prev_hash: str
    hash: str


@dataclass(frozen=True)
class ChainReport:
    ok: bool
    rows: int
    first_bad_id: int | None = None
    reason: str | None = None


def verify_rows(rows: Iterable[ChainRow]) -> ChainReport:
    prev = GENESIS_HASH
    n = 0
    for r in rows:
        n += 1
        if r.prev_hash != prev:
            return ChainReport(False, n, r.id, "prev_hash does not link to the previous row")
        expected = row_hash(id=r.id, ts=r.ts, phase=r.phase, user_id=r.user_id, agent_session=r.agent_session,
                            capability_id=r.capability_id, tool=r.tool, arguments_text=r.arguments_text,
                            verdict=r.verdict, approver=r.approver, prev_hash=r.prev_hash)
        if r.hash != expected:
            return ChainReport(False, n, r.id, "row content does not match its hash")
        prev = r.hash
    return ChainReport(True, n)


SELECT_CHAIN = ("SELECT id, ts, phase, user_id, agent_session, capability_id, tool, arguments::text, "
                "verdict, approver, prev_hash, hash FROM audit_log ORDER BY id")


def load_rows(*, connect: Callable = db.connect) -> list[ChainRow]:
    with connect("audit_reader") as conn:
        return [ChainRow(*r) for r in conn.execute(SELECT_CHAIN).fetchall()]


def recent(limit: int = 200, *, connect: Callable = db.connect) -> list[dict]:
    """Newest rows for the admin audit viewer. `arguments` is returned as text; the UI shows it
    escaped only (invariant 9)."""
    limit = max(1, min(int(limit), 500))
    with connect("audit_reader") as conn:
        rows = conn.execute(
            "SELECT id, ts, phase, user_id, agent_session::text, capability_id, tool, arguments::text, "
            "verdict, approver, hash FROM audit_log ORDER BY id DESC LIMIT %s", (limit,)).fetchall()
    keys = ("id", "ts", "phase", "user_id", "agent_session", "capability_id", "tool", "arguments",
            "verdict", "approver", "hash")
    return [{k: (v.isoformat() if isinstance(v, datetime) else v) for k, v in zip(keys, r)} for r in rows]
