"""Hand-off to the quarantined qllm-worker (C-08, invariant 4). Owner: Kareem.

The worker gets the raw bytes and returns either the four schema fields or a fixed error code.
We do NOT trust that answer: it is validated again here against contract 5 and the topic list
from the database, so a compromised worker still can't push anything else into D1.
"""

from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass

import httpx

from ..contracts.errors import ErrorCode
from ..contracts.syllabus import SyllabusExtraction, validate_extraction

log = logging.getLogger("uniguide.ingest")
_CODE = re.compile(r"^E_[A-Z_]{2,30}$")
TIMEOUT_S = 240.0   # Qwen on 4 container CPUs: ~70 s warm for a short syllabus, more for 20 pages


@dataclass(frozen=True)
class Outcome:
    extraction: SyllabusExtraction | None
    code: str | None          # set when extraction is None


def worker_url() -> str:
    return os.environ.get("QLLM_URL", "http://qllm-worker:8001").rstrip("/")


def extract(data: bytes, allowed_topics: frozenset[str], *, client: httpx.Client | None = None) -> Outcome:
    own = client is None
    client = client or httpx.Client(timeout=TIMEOUT_S, follow_redirects=False)
    try:
        r = client.post(f"{worker_url()}/v1/extract", content=data,
                        headers={"content-type": "application/octet-stream"})
        body = r.json()
    except (httpx.HTTPError, ValueError):
        log.warning("qllm-worker unreachable or returned non-JSON")
        return Outcome(None, ErrorCode.E_UPSTREAM.value)
    finally:
        if own:
            client.close()

    if r.status_code != 200:
        code = body.get("code") if isinstance(body, dict) else None
        return Outcome(None, code if isinstance(code, str) and _CODE.fullmatch(code) else ErrorCode.E_UPSTREAM.value)
    if not isinstance(body, dict) or set(body) != {"extraction"}:
        return Outcome(None, ErrorCode.E_SCHEMA.value)
    try:
        return Outcome(validate_extraction(body["extraction"], allowed_topics), None)
    except ValueError:
        return Outcome(None, ErrorCode.E_SCHEMA.value)
