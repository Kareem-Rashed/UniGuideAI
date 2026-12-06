"""Verification-suite fixtures: a real, throwaway, seeded Postgres per session (no mocks for SQL/RLS).

`make verify` starts pgvector (pinned by digest, no network) with db/migrations and the verified
seed, gives every component role its own random password, and points app.db at it. The database is
removed at the end. Requires Docker. Set VT_DB_PORT to reuse an already-running database instead.
"""

from __future__ import annotations

import os
import secrets
import socket
import subprocess
import time
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
IMAGE = "pgvector/pgvector:0.7.4-pg16@sha256:7bbb2558b9b73d23c4a7795d7a016cbb531ef5fb1e231115fa1aeac5129caf10"
ROLES = ("ingest_writer", "catalog_admin", "indexer", "retriever", "dispatch_rw", "advisor_rw",
         "audit_append", "flag_admin", "audit_reader", "spend_ledger", "mail_reader")
SUPER_PW = "verify-superuser-" + secrets.token_hex(8)
os.environ.setdefault("MODEL_CACHE", str(ROOT / "models" / "cache"))   # hash-verified local copy (make models)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _host_path(p: Path) -> str:
    return str(p).replace("\\", "/")


@pytest.fixture(scope="session")
def real_db():
    """Yields a `psql(sql)` helper that runs SQL as the superuser (only for setting up canaries and
    for the tamper test); the code under test uses its own least-privilege roles."""
    env = {f"DB_PASSWORD_{r.upper()}": "vt-" + secrets.token_hex(16) for r in ROLES}
    os.environ.update(env)
    os.environ["DB_HOST"] = "127.0.0.1"
    name = f"uniguide-vt-{uuid.uuid4().hex[:8]}"
    reuse = os.environ.get("VT_DB_PORT")
    if reuse:
        os.environ["PGPORT"] = reuse
        name = None
    else:
        port = _free_port()
        os.environ["PGPORT"] = str(port)
        cmd = ["docker", "run", "-d", "--rm", "--name", name, "-p", f"127.0.0.1:{port}:5432",
               "-e", f"POSTGRES_PASSWORD={SUPER_PW}", "-e", "POSTGRES_DB=uniguide",
               "-v", f"{_host_path(ROOT / 'db' / 'migrations')}:/docker-entrypoint-initdb.d:ro",
               "-v", f"{_host_path(ROOT / 'db' / 'seed' / 'out')}:/seed:ro"]
        for k, v in env.items():
            cmd += ["-e", f"{k}={v}"]
        subprocess.run(cmd + [IMAGE], check=True, capture_output=True,
                       env={**os.environ, "MSYS_NO_PATHCONV": "1"})
        deadline = time.time() + 180
        while time.time() < deadline:
            logs = subprocess.run(["docker", "logs", name], capture_output=True, text=True).stdout + \
                subprocess.run(["docker", "logs", name], capture_output=True, text=True).stderr
            if "init process complete" in logs and subprocess.run(
                    ["docker", "exec", name, "pg_isready", "-U", "postgres", "-d", "uniguide"],
                    capture_output=True).returncode == 0:
                break
            time.sleep(1)
        else:
            raise RuntimeError("verification database did not start")

    def psql(sql: str) -> str:
        assert name, "superuser access needs the suite-owned container"
        r = subprocess.run(["docker", "exec", "-i", name, "psql", "-U", "postgres", "-d", "uniguide",
                            "-qAt", "-v", "ON_ERROR_STOP=1"], input=sql, capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError(r.stderr)
        return r.stdout.strip()

    yield psql
    if name:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True)


@pytest.fixture
def session_id() -> str:
    return str(uuid.uuid4())
