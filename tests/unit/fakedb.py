"""A scripted stand-in for app.db.connect in unit tests (no Postgres needed).

    fake = FakeDB(results=[[(True,)]])          # one result per execute() call, in order
    with fake("dispatch_rw") as conn: ...
    fake.calls -> [(role, sql, params), ...]

`fail=True` makes connect() raise, to test fail-closed paths.
"""

from __future__ import annotations

from contextlib import contextmanager
from typing import Any


class _Cursor:
    def __init__(self, rows: list[tuple] | None, rowcount: int) -> None:
        self._rows = rows or []
        self.rowcount = rowcount

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return list(self._rows)


class FakeDB:
    def __init__(self, results: list[Any] | None = None, *, fail: bool = False) -> None:
        self.results = list(results or [])
        self.fail = fail
        self.calls: list[tuple[str, str, Any]] = []
        self.roles: list[tuple[str, dict]] = []

    @contextmanager
    def __call__(self, role: str, **ids):
        if self.fail:
            raise ConnectionError("db down")
        self.roles.append((role, ids))
        outer = self

        class Conn:
            def execute(self, sql: str, params: Any = None):
                outer.calls.append((role, sql, params))
                nxt = outer.results.pop(0) if outer.results else None
                if isinstance(nxt, Exception):
                    raise nxt
                if isinstance(nxt, int):
                    return _Cursor(None, nxt)
                return _Cursor(nxt, len(nxt or []))

        yield Conn()
