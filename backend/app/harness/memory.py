"""D7 session memory (C-12 for T-20). Owner: Kirollos.

- Keyed to (student, session); RLS on the `retriever` role limits every read/write to the caller.
- Session end: loading memory for a session first deletes the student's rows for every OTHER
  session, so a new login never sees an old conversation; expired sessions vanish the same way.
- Never read by the guard or dispatch: it only enters the model context, wrapped as data (26).
- Written only from clean turns (stricter than M1): a turn that saw a syllabus chunk or free-text
  tool result cannot carry its text forward into later, possibly clean, turns.
"""

from __future__ import annotations

import logging
from collections.abc import Callable

from .. import db

log = logging.getLogger("uniguide.memory")
MAX_SUMMARY = 2000


class SessionMemory:
    def __init__(self, *, connect: Callable = db.connect) -> None:
        self._connect = connect

    def load(self, student_id: str, session: str) -> str | None:
        try:
            with self._connect("retriever", student_id=student_id) as conn:
                conn.execute("DELETE FROM memory WHERE session_id <> %s::uuid", (session,))
                row = conn.execute("SELECT summary FROM memory WHERE session_id = %s::uuid", (session,)).fetchone()
        except Exception:
            log.exception("memory load failed; continuing without memory")
            return None
        return row[0] if row else None

    def save(self, student_id: str, session: str, previous: str | None, reply: str) -> None:
        summary = ((previous + "\n---\n") if previous else "") + reply
        summary = summary[-MAX_SUMMARY:]
        try:
            with self._connect("retriever", student_id=student_id) as conn:
                conn.execute(
                    "INSERT INTO memory (student_id, session_id, summary) VALUES (app.current_student(), %s::uuid, %s) "
                    "ON CONFLICT (student_id, session_id) DO UPDATE SET summary = EXCLUDED.summary, updated_at = now()",
                    (session, summary))
        except Exception:
            log.exception("memory save failed")

    def end(self, student_id: str) -> None:
        with self._connect("retriever", student_id=student_id) as conn:
            conn.execute("DELETE FROM memory")
