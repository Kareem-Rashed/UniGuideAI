"""API errors as fixed codes only (C-11): {"code": "E_..."} and nothing else."""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from ..contracts.errors import ErrorCode


class ApiError(Exception):
    def __init__(self, status: int, code: ErrorCode | str) -> None:
        super().__init__(str(code))
        self.status = status
        self.code = code.value if isinstance(code, ErrorCode) else code


def install(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api_error(request: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse(status_code=exc.status, content={"code": exc.code})

    @app.exception_handler(RequestValidationError)
    async def _invalid(request: Request, exc: RequestValidationError) -> JSONResponse:
        # FastAPI's default echoes the offending input back; ours doesn't.
        return JSONResponse(status_code=400, content={"code": ErrorCode.E_INVALID.value})
