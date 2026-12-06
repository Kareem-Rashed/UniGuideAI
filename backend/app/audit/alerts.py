"""Alert on bursts of blocked calls (C-05, detective; runbook trigger A1/A2). Owner: Mostafa.

A blocked call is any audit verdict that starts with 'denied' or is a token / taint / unknown-tool
code. One student producing several in a minute means something in their context (a syllabus, a
petition note, their own messages) is pushing the agent toward forbidden actions; many across
students means a wider campaign or a bug. Both raise an alert; stopping the agent stays a human
decision (kill switch, docs/runbook.md), so a noisy detector cannot take the service down.

Alerts go to the `uniguide.alert` logger as one JSON line each (collected by `docker compose logs`)
and are kept in memory for the admin audit page.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from collections import deque
from dataclasses import asdict, dataclass

from ..contracts.audit import AuditEvent

alert_log = logging.getLogger("uniguide.alert")

BLOCKED_CODES = ("E_TOKEN", "E_TAINTED", "E_UNKNOWN_TOOL", "E_DENIED", "E_CONFIRM_REQUIRED",
                 "E_STEP_LIMIT", "E_KILL_SWITCH", "E_BUDGET", "E_RATE_LIMIT")
PER_USER_THRESHOLD = 5      # blocked calls by one user ...
GLOBAL_THRESHOLD = 20       # ... or by everyone ...
WINDOW_SECONDS = 60         # ... within this window


def is_blocked(verdict: str) -> bool:
    return verdict.startswith("denied") or any(verdict.endswith(c) for c in BLOCKED_CODES)


@dataclass(frozen=True)
class Alert:
    ts: float
    kind: str           # 'burst_user' | 'burst_global'
    user_id: str | None
    count: int
    window_seconds: int


class BurstDetector:
    def __init__(self, per_user: int = PER_USER_THRESHOLD, global_: int = GLOBAL_THRESHOLD,
                 window: int = WINDOW_SECONDS) -> None:
        self.per_user, self.global_, self.window = per_user, global_, window
        self._by_user: dict[str, deque[float]] = {}
        self._all: deque[float] = deque()
        self._alerted_user: dict[str, float] = {}
        self._alerted_global = 0.0
        self.recent: deque[Alert] = deque(maxlen=200)
        self._lock = threading.Lock()

    def observe(self, event: AuditEvent, *, now: float | None = None) -> list[Alert]:
        if event.phase not in ("proposal", "result") or not is_blocked(event.verdict):
            return []
        t = time.time() if now is None else now
        fired: list[Alert] = []
        with self._lock:
            q = self._by_user.setdefault(event.user_id, deque())
            for d in (q, self._all):
                d.append(t)
                while d and d[0] <= t - self.window:
                    d.popleft()
            # One alert per window per scope, so a sustained burst doesn't flood the log.
            if len(q) >= self.per_user and t - self._alerted_user.get(event.user_id, 0) >= self.window:
                self._alerted_user[event.user_id] = t
                fired.append(Alert(t, "burst_user", event.user_id, len(q), self.window))
            if len(self._all) >= self.global_ and t - self._alerted_global >= self.window:
                self._alerted_global = t
                fired.append(Alert(t, "burst_global", None, len(self._all), self.window))
            self.recent.extend(fired)
        for a in fired:
            alert_log.warning(json.dumps({"alert": a.kind, **asdict(a)}))
        return fired


detector = BurstDetector()
