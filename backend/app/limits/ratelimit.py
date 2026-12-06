"""Per-user request rate limit (C-02 for T-08, T-18). Owner: Mostafa.

15 requests per rolling minute per authenticated subject on the chat and upload endpoints
(IMPLEMENTATION.md §6.8). In-process sliding window: the backend is a single process (DV-10).
Keyed by the verified subject, never by IP or anything the client sends.
"""

from __future__ import annotations

import threading
import time
from collections import deque

LIMIT_PER_MINUTE = 15


class RateLimiter:
    def __init__(self, limit: int = LIMIT_PER_MINUTE, window: float = 60.0) -> None:
        self.limit, self.window = limit, window
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def allow(self, subject: str, *, now: float | None = None) -> bool:
        t = time.monotonic() if now is None else now
        with self._lock:
            q = self._hits.setdefault(subject, deque())
            while q and q[0] <= t - self.window:
                q.popleft()
            if len(q) >= self.limit:
                return False
            q.append(t)
            return True


limiter = RateLimiter()
