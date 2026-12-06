"""Single-use `jti` store for capability and upload tokens (C-10, T-15). Owner: Mikhael.

In-process: the backend runs one uvicorn process (compose), and guard, dispatch and ingest all live
in it, so every token is minted and consumed in the same process. If the backend is ever scaled
out, this must move to Postgres (recorded in docs/deviations.md DV-10).

Bounded: when full of unexpired entries it refuses new ones (fail closed) rather than evicting a
live jti, which would re-open a replay window.
"""

from __future__ import annotations

import threading
import time


class ReplayStore:
    def __init__(self, max_entries: int = 100_000) -> None:
        self._seen: dict[str, int] = {}
        self._lock = threading.Lock()
        self._max = max_entries

    def consume(self, jti: str, exp: int, *, now: int | None = None) -> bool:
        """Record `jti` as used. Returns False if it was already used (replay) or the store is full."""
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

    def __len__(self) -> int:
        return len(self._seen)
