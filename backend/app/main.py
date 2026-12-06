"""FastAPI entrypoint. Only the Next.js BFF talks to this service (decision 10)."""

from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from .api import errors as api_errors
from .api import auth, chat, portal, uploads
from .config import Settings
from .contracts.errors import ErrorCode

log = logging.getLogger("uniguide")

settings = Settings.from_env()

app = FastAPI(title="UniGuide AI backend", version="0.1.0",
              docs_url=None if settings.env == "prod" else "/docs", redoc_url=None)


api_errors.install(app)
app.include_router(auth.router)
app.include_router(uploads.router)
app.include_router(chat.router)
app.include_router(portal.router)


@app.exception_handler(Exception)
async def _no_leaks(request: Request, exc: Exception) -> JSONResponse:
    """C-11 / T-13: never return stack traces or SQL text to a client."""
    log.exception("unhandled error on %s", request.url.path)
    return JSONResponse(status_code=500, content={"code": ErrorCode.E_INTERNAL.value})


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok", "llm_mode": settings.llm_mode}
