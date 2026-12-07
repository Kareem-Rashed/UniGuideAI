"""qllm-worker's only endpoint (TB-4). Owner: Kirollos (hand-off contract: Kareem).

POST /v1/extract   body: the raw uploaded bytes (application/octet-stream)
  200 {"extraction": {course_code, credit_hours, topics_covered, match_confidence}}
  4xx {"code": "E_..."}       fixed codes only; never any text from the file
GET  /healthz

Reachable only on net_app (internal: no internet, no DB). The backend is the only caller and
re-validates the JSON itself; nothing here is trusted on the other side.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from text_extract import MAX_BYTES
from worker import ExtractionFailed, extract

log = logging.getLogger("qllm-worker")

# The fixed NVTU topic list (contract 5): a copy of db/seed/out/topics.json, kept identical by a unit test.
ALLOWED_TOPICS = frozenset(json.loads(Path(__file__).with_name("topics.json").read_text()))

app = FastAPI(title="qllm-worker", docs_url=None, redoc_url=None, openapi_url=None)


@app.on_event("startup")
def _warm_up() -> None:
    """In model mode, hash-verify and load Qwen in the background at start-up (C-03, T-05): a tampered
    model is refused before any student request, and the first upload doesn't pay the ~50-90 s load."""
    import os
    import threading
    if os.environ.get("QLLM_MODE", "stub") != "model":
        return

    def load() -> None:
        try:
            from model_inference import _load_engine
            _load_engine()
            log.warning("Q-LLM loaded and hash-verified")
        except Exception as exc:                 # ModelIntegrityError etc.: requests will fail closed (500)
            log.error("Q-LLM failed to load: %s", type(exc).__name__)
    threading.Thread(target=load, name="qllm-warmup", daemon=True).start()


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/v1/extract")
async def extract_endpoint(request: Request) -> JSONResponse:
    body = bytearray()
    async for chunk in request.stream():          # stop reading as soon as the limit is passed
        body.extend(chunk)
        if len(body) > MAX_BYTES:
            return JSONResponse(status_code=413, content={"code": "E_FILE_TOO_LARGE"})
    try:
        result = extract(bytes(body), ALLOWED_TOPICS)
    except ExtractionFailed as exc:
        return JSONResponse(status_code=422, content={"code": exc.code})
    except Exception:
        log.error("extraction crashed")            # no exception text: it could quote the file
        return JSONResponse(status_code=500, content={"code": "E_INTERNAL"})
    return JSONResponse(status_code=200, content={"extraction": result.model_dump()})
