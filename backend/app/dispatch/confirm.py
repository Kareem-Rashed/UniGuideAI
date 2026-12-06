"""Student Confirm for drop_section, bound to the exact call (C-07 / R10 student side; T-01, T-17, T-20).

Flow: the guard sees a proposed drop_section -> `request()` stores (student, session, tool, args
hash) under a random confirm_id and the chat reply asks the student. Only the student's own POST
/v1/chat/confirm (BFF CSRF + verified JWT, same student and session) can `approve()` it. Tool
dispatch then `consume()`s an approved record matching the capability's student, tool and argument
hash before it runs the drop. The check lives in dispatch, so a guard bug cannot skip it, and a
confirmation for CSCE-3401-01 cannot be spent on any other section.

Records expire after 5 minutes and are single use. In-process, like the jti store (DV-10).
"""

from __future__ import annotations

import secrets
import threading
import time
from dataclasses import dataclass

TTL_SECONDS = 300


@dataclass
class _Pending:
    student_id: str
    session: str
    tool: str
    args_sha256: str
    args: dict
    expires: float
    approved: bool = False


class ConfirmStore:
    def __init__(self) -> None:
        self._items: dict[str, _Pending] = {}
        self._lock = threading.Lock()

    def _purge(self, now: float) -> None:
        for k in [k for k, v in self._items.items() if v.expires <= now]:
            del self._items[k]

    def request(self, *, student_id: str, session: str, tool: str, args_sha256: str, args: dict,
                now: float | None = None) -> str:
        t = time.time() if now is None else now
        cid = secrets.token_urlsafe(24)
        with self._lock:
            self._purge(t)
            self._items[cid] = _Pending(student_id, session, tool, args_sha256, dict(args), t + TTL_SECONDS)
        return cid

    def approve(self, confirm_id: str, *, student_id: str, session: str,
                now: float | None = None) -> _Pending | None:
        t = time.time() if now is None else now
        with self._lock:
            self._purge(t)
            p = self._items.get(confirm_id)
            if p is None or p.approved or p.student_id != student_id or p.session != session:
                return None
            p.approved = True
            return p

    def cancel(self, confirm_id: str, *, student_id: str, session: str) -> bool:
        with self._lock:
            p = self._items.get(confirm_id)
            if p is None or p.student_id != student_id or p.session != session:
                return False
            del self._items[confirm_id]
            return True

    def consume(self, *, student_id: str, tool: str, args_sha256: str, now: float | None = None) -> bool:
        t = time.time() if now is None else now
        with self._lock:
            self._purge(t)
            for k, p in self._items.items():
                if p.approved and p.student_id == student_id and p.tool == tool and p.args_sha256 == args_sha256:
                    del self._items[k]
                    return True
        return False


confirms = ConfirmStore()
