"""Database connections, one Postgres role per component (C-04, contract 1). Owner: Kareem.

Every call opens a short transaction as the component's own role (e.g. `ingest_writer`), with the
caller's identity set via set_config(..., is_local => true). "Local" means the setting dies with the
transaction, so it can never leak into another request. Row-level security then filters every
query by that identity. The identity must come from a verified token (invariant 3), never from
request bodies or model output; this module just trusts its caller on that.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterator
from contextlib import contextmanager

import psycopg

ROLES = frozenset({"ingest_writer", "catalog_admin", "indexer", "retriever",
                   "dispatch_rw", "advisor_rw", "audit_append", "flag_admin",
                   "audit_reader", "spend_ledger"})
STUDENT_ID_RE = re.compile(r"^[0-9]{7}$")
ADVISOR_ID_RE = re.compile(r"^ADV[0-9]{3}$")


@contextmanager
def connect(role: str, *, student_id: str | None = None,
            advisor_id: str | None = None) -> Iterator[psycopg.Connection]:
    """Yield a connection inside one transaction (committed on success, rolled back on error)."""
    if role not in ROLES:
        raise ValueError("unknown role")
    if student_id is not None and not STUDENT_ID_RE.fullmatch(student_id):
        raise ValueError("bad student id")
    if advisor_id is not None and not ADVISOR_ID_RE.fullmatch(advisor_id):
        raise ValueError("bad advisor id")
    conn = psycopg.connect(
        host=os.environ.get("DB_HOST", "postgres"),
        dbname=os.environ.get("DB_NAME", "uniguide"),
        user=role,
        password=os.environ[f"DB_PASSWORD_{role.upper()}"],
        connect_timeout=5,
        options="-c search_path=app,public,pg_temp -c statement_timeout=10000",  # public: pgvector types/operators (PG16: nobody else can CREATE there)
    )
    try:
        with conn.transaction():
            if student_id is not None:
                conn.execute("SELECT set_config('app.current_student_id', %s, true)", (student_id,))
            if advisor_id is not None:
                conn.execute("SELECT set_config('app.current_advisor_id', %s, true)", (advisor_id,))
            yield conn
    finally:
        conn.close()
