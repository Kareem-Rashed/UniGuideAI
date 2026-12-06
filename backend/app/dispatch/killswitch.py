"""Kill switch (C-05 responsive; invariant 10; flow 19). Owner: Mostafa (flag), Kirollos (hook).

Tool dispatch calls `assert_off()` before every DB write and every MCP call. The flag lives in
D-ops `system_flags` (row 'agent_kill_switch'). Fail closed: if the row is missing, the value is
not a boolean, or the database cannot be read, the switch counts as ON and the action is refused.

Turning it on stops every side effect immediately; read-only tools keep working so students can
still see their record. Only `flag_admin` (the admin CMS endpoint, MFA-gated) can change it, and
every change writes an 'admin' audit row.
"""

from __future__ import annotations

import logging
from collections.abc import Callable

from .. import db
from ..audit.writer import record
from ..contracts.audit import AuditEvent

log = logging.getLogger("uniguide.killswitch")
FLAG = "agent_kill_switch"


class KillSwitchOn(Exception):
    pass


def is_on(*, connect: Callable = db.connect) -> bool:
    try:
        with connect("dispatch_rw") as conn:
            row = conn.execute("SELECT value FROM system_flags WHERE key = %s", (FLAG,)).fetchone()
    except Exception:
        log.exception("kill switch unreadable: treating as ON")
        return True
    if row is None or not isinstance(row[0], bool):
        return True
    return row[0]


def assert_off(*, connect: Callable = db.connect) -> None:
    if is_on(connect=connect):
        raise KillSwitchOn()


def state(*, connect: Callable = db.connect) -> dict:
    """For the admin page: read as flag_admin, so the admin view shows the same row dispatch reads."""
    try:
        with connect("flag_admin") as conn:
            row = conn.execute("SELECT value, changed_by, changed_at FROM system_flags WHERE key = %s",
                               (FLAG,)).fetchone()
    except Exception:
        return {"on": True, "changed_by": None, "changed_at": None, "readable": False}
    if row is None:
        return {"on": True, "changed_by": None, "changed_at": None, "readable": False}
    return {"on": bool(row[0]), "changed_by": row[1], "changed_at": row[2].isoformat(), "readable": True}


def set_state(on: bool, *, admin_id: str, connect: Callable = db.connect,
              audit: Callable[[AuditEvent], None] = record) -> dict:
    # Audit first: a toggle with no record of who did it is not allowed.
    audit(AuditEvent(phase="admin", user_id=admin_id, tool="kill_switch",
                     arguments={"on": on}, verdict="OK", approver=admin_id))
    with connect("flag_admin") as conn:
        n = conn.execute("UPDATE system_flags SET value = %s, changed_by = %s, changed_at = now() WHERE key = %s",
                         (on, admin_id, FLAG)).rowcount
    if n != 1:
        raise RuntimeError("kill switch row missing")
    return state(connect=connect)
